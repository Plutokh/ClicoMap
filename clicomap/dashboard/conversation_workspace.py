"""Everyday policy UX: a short conversation opens a reproducible result workspace."""
from datetime import datetime
from contextlib import nullcontext
from copy import deepcopy
from functools import partial
from html import escape
from zoneinfo import ZoneInfo
from urllib.parse import urlsplit
import math
import sqlite3

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from clicomap.assistant.conversation_state import calculation_source,result_revision
from clicomap.assistant.conversation import CAPABILITIES,new_state,respond,exports
from clicomap.assistant.conversation_models import validate_result
from . import planning_data as data
from .conversation_style import inject
from .theme import palette,style_fig
from .conversation_history import HistoryStore,browser_profile,new_id,copy_history
from .policy_workbench import (EXAMPLES,PRACTICE_FOLLOWUP,PRACTICE_QUESTION,budget_period_caption,draft,focus_composer,
                               guide_followup_complete,guide_step,render_context,render_examples,render_followups,start_guide)
from .side_panel import docked, select as select_panel
from . import analysis_sectors, header
from .answer_presentation import is_voc_material_result,render_voc_followup_conditions,voc_followup_results

NOTICE_BUDGET_VIEW_CACHE='cw_notice_budget_view'

# Trusted, static UI code only. No question, model output or connection setting
# is interpolated here. A new result must be visible and announced to keyboard
# and screen-reader users instead of leaving focus in the old bottom composer.
RESULT_FOCUS_SCRIPT='''<script>
requestAnimationFrame(() => {
  const input = document.activeElement;
  // A delayed result render must not interrupt the next question being typed.
  const modelView = document.querySelector('.st-key-cw_model_implementation');
  if (!modelView && input?.getAttribute('data-testid') === 'stChatInputTextArea'
      && !input.disabled && input.getClientRects().length && input.value.trim()) return;
  if (input?.getAttribute('data-testid') === 'stChatInputTextArea') input.blur();
  const title = document.querySelector('.cw-board-title, .cw-answer h2, .st-key-cw_shell h3');
  if (title) { title.setAttribute('tabindex', '-1'); title.focus({preventScroll: true}); }
  for (const main of document.querySelectorAll('[data-testid="stAppScrollToBottomContainer"], [data-testid="stMain"]')) {
    main.scrollTo({top: 0, behavior: 'auto'});
  }
});
</script>'''

COMPOSER_FOCUS_SCRIPT='''<script>
requestAnimationFrame(() => {
  const input = document.querySelector('.st-key-cw_composer textarea');
  if (input && !input.disabled) input.focus();
});
</script>'''


def _resources():
    resources=dict(regions=[],capss=pd.DataFrame(),versions={});errors=[]
    try:
        geo=data.load_geography()
        if geo is not None:resources['regions']=[dict(code=str(x.sgg_code),name=x.sido_name+' '+x.sgg_short_name) for x in geo.itertuples()]
    except (OSError,ValueError,KeyError):errors.append('지역 목록을 준비하지 못했습니다.')
    try:
        capss=data.load_capss()
        versions=data.data_versions('emissions',None)
        if capss is not None:resources['capss']=capss
        resources['versions']=versions
    except (OSError,ValueError,KeyError):errors.append('지역 배출자료를 준비하지 못했습니다. 공개 참고 단가·효과 또는 보유 예측·관측 기록은 해당 근거 범위에서 검토할 수 있습니다.')
    from clicomap.data_access.indoor_schedule import load_indoor_schedule
    from clicomap.data_access.voc import load_voc
    from clicomap.data_access.shore_power import load_shore_power
    for key,loader in [('indoor',load_indoor_schedule),('voc',load_voc),('shore',load_shore_power)]:
        try:resources[key]=loader()
        except (OSError,ValueError,KeyError):errors.append(key+' 분야의 근거 자료를 준비하지 못했습니다.')
    from clicomap.data_access.integrated_inventory import load_integrated_inventory
    try:resources['joint']=load_integrated_inventory()
    except (OSError,ValueError,KeyError):errors.append('9종 공동 재고를 준비하지 못해 기본 재고의 확보 물질만 사용합니다.')
    from clicomap.data_access.policy_portfolio import load_portfolio
    try:resources['portfolio']=load_portfolio()
    except (OSError,ValueError,KeyError):errors.append('실행 정책의 공개 단가·계수 자료를 준비하지 못했습니다.')
    from clicomap.data_access.seasonal_activity import load_seasonal_activity
    try:resources['seasonal']=load_seasonal_activity()
    except (OSError,ValueError,KeyError):errors.append('달력 평가의 월별 가스 이용 자료를 준비하지 못했습니다.')
    from clicomap.data_access.household_gas_tariffs import load_household_gas_tariffs
    try:resources['household_gas_tariffs']=load_household_gas_tariffs()
    except (OSError,ValueError,KeyError):errors.append('주택난방 공표 요금을 준비하지 못했습니다. 가스 변동단가를 직접 입력할 수 있습니다.')
    from clicomap.data_access.inventory_fuel_proxy import load_inventory_fuel_proxy
    try:resources['inventory_fuel_proxy']=load_inventory_fuel_proxy()
    except (OSError,ValueError,KeyError):errors.append('선택형 공동 물질 대용 시나리오의 검수 자료를 준비하지 못했습니다.')
    return resources,errors


def _queue(text):
    st.session_state['cw_pending']=text


def _capture_submission():
    # Preserve the trigger before navigation or a later render clears it.
    text = st.session_state.get('cw_message')
    if isinstance(text, str) and text.strip():
        _queue(text)


def _history_ready():
    """Keep the current session usable while its browser identity arrives."""
    from clicomap.data_access.paths import DataPaths
    st.session_state.setdefault('cw_thread_id',new_id())
    st.session_state.setdefault('cw_transcript',deepcopy(st.session_state['cw_state']['messages']))
    if 'cw_history_store' not in st.session_state:
        st.session_state['cw_history_store']=HistoryStore()
        st.session_state['cw_history_owner']=new_id()
    elif type(st.session_state['cw_history_store']) is not HistoryStore:
        # A Streamlit code reload retains session objects from the old class.
        # Reopen durable data with the current API instead of retaining methods
        # from the previous module. Preserve ephemeral sessions as well.
        previous=st.session_state['cw_history_store'];owner=st.session_state['cw_history_owner']
        try:
            refreshed=HistoryStore(previous.path)
            if previous.path is None:
                copy_history(previous,refreshed,owner)
            st.session_state['cw_history_store']=refreshed
        except (OSError,sqlite3.Error,ValueError):
            st.session_state['cw_history_error']='기록 연결을 새로 준비하지 못했습니다. 현재 대화는 유지했습니다.'
    profile=browser_profile()
    if profile and profile['persistent'] and st.session_state.get('cw_history_owner')!=profile['id']:
        previous=st.session_state['cw_history_store'];owner=st.session_state['cw_history_owner']
        try:
            store=HistoryStore(DataPaths.from_environment().output_path('conversation-history/history.sqlite3'))
            if previous.path is None:copy_history(previous,store,owner,profile['id'])
            st.session_state.update(cw_history_store=store,cw_history_owner=profile['id'],cw_history_durable=True)
            st.session_state.pop('cw_history_saved',None)
            st.session_state.pop('cw_history_error',None)
        except (OSError,sqlite3.Error,ValueError):
            st.session_state['cw_history_error']='자동 저장을 준비하지 못해 현재 탭의 기록을 유지하고 있습니다.'
    elif profile and not profile['persistent']:
        st.session_state['cw_history_error']='브라우저 저장을 사용할 수 없어 현재 탭에서만 기록을 유지합니다.'
    # Also retain the conversation already open before this feature was loaded.
    _save_history()


def _save_history():
    if st.session_state.get('cw_open_analysis') or not st.session_state.get('cw_transcript'):
        return
    state=st.session_state['cw_state']
    from .conversation_history import save_signature

    try:
        signature=save_signature(st.session_state['cw_thread_id'],state,st.session_state.get('cw_reviews',{}))
        if st.session_state.get('cw_history_saved')==signature:return
        st.session_state['cw_history_store'].save(st.session_state['cw_history_owner'],st.session_state['cw_thread_id'],
            state,st.session_state.get('cw_reviews',{}),st.session_state['cw_transcript'])
        st.session_state['cw_history_saved']=signature
        if st.session_state.get('cw_history_durable'):st.session_state.pop('cw_history_error',None)
    except (OSError,sqlite3.Error,ValueError,TypeError,KeyError,MemoryError):
        st.session_state['cw_history_error']='기록의 자동 저장을 완료하지 못했습니다. 현재 대화는 유지되며 결과를 파일로 내려받을 수 있습니다.'


def _reset_chat():
    _save_history()
    st.session_state.update(cw_state=new_state(),cw_thread_id=new_id(),cw_transcript=[],cw_next_view='대화',cw_history_menu=False)
    for key in ('cw_pending','cw_example_draft','cw_message','cw_reviews','cw_open_analysis','cw_open_analysis_id','cw_history_saved','cw_history_select',
                'cw_record_audit_proof','cw_record_audit_pair','cw_compare_return','cw_comparison_tab',
                'cw_compare_saved_query_base','cw_compare_saved_query_alternative',
                'cw_focus_composer','cw_pending_public','cw_calculation_panel','cw_result_drawer','cw_model_details_panel','cw_guide_active',
                'cw_home_guide','cw_report_menu','cw_report_pdf','cw_report_candidates','cw_report_close',
                'cw_guide_first_revision',NOTICE_BUDGET_VIEW_CACHE):
        st.session_state.pop(key,None)


def open_home():
    _reset_chat()
    st.session_state['view_mode'] = 'Assistant'
    for key in ('cw_expert', 'cw_expert_prepare'):
        st.session_state.pop(key, None)
    st.query_params.pop('view', None)


def _open_history(record_id,analysis=False,*,from_compare=False):
    _save_history()
    try:
        saved=st.session_state['cw_history_store'].load(st.session_state['cw_history_owner'],record_id,analysis=analysis)
    except (OSError,sqlite3.Error,ValueError,KeyError,TypeError):
        st.session_state['cw_history_error']='이 기록을 열지 못했습니다. 현재 대화는 유지했습니다.';return
    st.session_state['cw_history_menu']=False
    st.session_state.pop('cw_pending',None)
    st.session_state.pop('cw_calculation_panel',None)
    st.session_state.pop('cw_result_drawer',None)
    st.session_state.pop('cw_guide_active',None)
    st.session_state.pop('cw_guide_first_revision',None)
    st.session_state.pop('cw_history_select',None)
    st.session_state['cw_compare_return'] = from_compare
    st.session_state.pop(NOTICE_BUDGET_VIEW_CACHE,None)
    if analysis:
        st.session_state['cw_open_analysis']=saved
        st.session_state['cw_open_analysis_id']=record_id
        if not from_compare:
            st.session_state.pop('cw_record_audit_pair',None)
        st.session_state['cw_next_view']='결과'
    else:
        st.session_state.update(cw_state=saved['state'],cw_reviews=saved['reviews'],cw_transcript=saved['transcript'],
            cw_thread_id=record_id,cw_next_view='대화')
        st.session_state.pop('cw_open_analysis',None)
        st.session_state.pop('cw_open_analysis_id',None)
    st.session_state.pop('cw_record_audit_proof',None)


def _history_page(page=0):
    st.session_state['cw_history_page']=max(0,page)
    for key in ('cw_thread_choice','cw_analysis_choice'):st.session_state.pop(key,None)


def _compare_history():
    st.session_state['cw_history_menu']=False
    analysis_sectors.open_view('기록 비교')


def _history_menu():
    with st.expander('대화와 분석 기록'):
        st.button('저장된 분석 비교',key='cw_compare_history',on_click=_compare_history,width='stretch')
        st.caption('새 대화를 시작해도 기록은 남습니다. 같은 브라우저와 실행 환경에서 다시 열 수 있습니다.' if st.session_state.get('cw_history_durable') else '현재 탭의 기록입니다. 브라우저 저장이 준비되면 자동으로 보관합니다.')
        query=st.text_input('기록 검색',placeholder='지역이나 질문으로 찾기',key='cw_history_query',on_change=_history_page)
        store=st.session_state['cw_history_store'];owner=st.session_state['cw_history_owner']
        page=st.session_state.get('cw_history_page',0)
        try:threads=store.threads(owner,query,page*100);analyses=store.analyses(owner,query,page*100)
        except (OSError,sqlite3.Error,ValueError,TypeError):
            st.caption('기록 목록을 읽지 못했습니다. 현재 대화는 계속 사용할 수 있습니다.');return
        if threads:
            if not query and not page:
                st.caption('최근 대화')
                for thread in threads[:3]:
                    st.button(thread['title'],key='cw_recent_'+thread['id'],on_click=_open_history,
                              args=(thread['id'],),icon=':material/chat_bubble_outline:',width='stretch')
            choices={t['id']:t for t in threads}
            selected=st.selectbox('과거 대화',list(choices),format_func=lambda x,items=choices:items[x]['title']+' · '+items[x]['updated'][5:16].replace('T',' '),key='cw_thread_choice')
            st.button('대화 이어보기',key='cw_load_thread',on_click=_open_history,args=(selected,),width='stretch')
        else:st.caption('이 페이지에 표시할 대화가 없습니다.' if page else '아직 저장한 대화가 없습니다.' if not query else '일치하는 대화가 없습니다.')
        if analyses:
            choices={a['id']:a for a in analyses}
            selected=st.selectbox('과거 분석',list(choices),format_func=lambda x,items=choices:(items[x].get('scope') or items[x]['question'][:38])+' · '+items[x]['saved'][5:16].replace('T',' ')+' · 계산 '+str(items[x]['revision']),key='cw_analysis_choice')
            if choices[selected].get('scope'):st.caption(choices[selected]['scope'])
            st.button('분석 결과 다시 보기',key='cw_load_analysis',on_click=_open_history,args=(selected,True),width='stretch')
        else:st.caption('계산을 마친 분석이 여기에 모입니다.')
        if page or len(threads)==100 or len(analyses)==100:
            st.caption(f'기록 목록 {page+1}페이지')
            left,right=st.columns(2)
            left.button('이전 기록 목록',key='cw_history_previous',disabled=page==0,on_click=_history_page,args=(page-1,),width='stretch')
            right.button('다음 기록 목록',key='cw_history_next',disabled=len(threads)<100 and len(analyses)<100,on_click=_history_page,args=(page+1,),width='stretch')
        st.caption('연결 키와 AI 설정은 기록에 포함하지 않습니다.')


def _matches_clarification(state,message):
    prompt=(state.get('clarification') or {}).get('prompt')
    return message['role']=='assistant' and bool(prompt and prompt in message['content'])


def _send(text,resources,config,use_ai,*,report_name=None):
    from clicomap.assistant.analysis_history_question import requested as compare_history
    from clicomap.assistant.local_evidence_question import review_requested
    from clicomap.assistant.meeting_brief_question import VIEW as BRIEF_VIEW, read_only as brief_request

    st.session_state.pop('cw_example_draft',None)
    comparing=compare_history(text,st.session_state.get('cw_state'))
    st.session_state.pop('cw_record_audit_proof',None)
    open_analysis = st.session_state.get('cw_open_analysis')
    read_archive = open_analysis if open_analysis and not comparing and (
        brief_request(text,open_analysis['state']) or review_requested(text,open_analysis['state'])) else None
    archived=None if comparing or read_archive else st.session_state.pop('cw_open_analysis',None)
    if archived:
        st.session_state.pop('cw_open_analysis_id',None)
        st.session_state.pop('cw_compare_return',None)
        st.session_state.update(cw_state=deepcopy(archived['state']),cw_reviews=deepcopy(archived['reviews']),
            cw_transcript=deepcopy(archived['transcript']),cw_thread_id=new_id())
        if not st.session_state['cw_transcript']:
            st.session_state['cw_transcript']=[dict(role='user',content=archived['state']['question']),dict(role='assistant',content=archived['state']['result']['summary'])]
    def resolve_action_review(doc, choice):
        from .forecast_action_rule_view import _resolve_view

        return _resolve_view(doc, choice)

    prior = read_archive['state'] if read_archive else st.session_state.get('cw_state')
    today = datetime.now(ZoneInfo('Asia/Seoul')).date().isoformat()
    with st.spinner('질문과 자료를 확인하고 있습니다…'):
        state=respond(prior,text,resources,config=config,use_llm=use_ai,
            today=today,action_review_resolver=resolve_action_review)
        review = None
        view = state.get('view_request')
        result = state.get('result')
        requested_brief = view == BRIEF_VIEW and result != (prior or {}).get('result')
        if (not read_archive and (not view or requested_brief) and result
                and result['kind'] in ('comparison','portfolio','requirements','calendar','capacity')
                and str(result_revision(state)) not in st.session_state.get('cw_reviews',{})):
            replay = partial(respond,prior,text,resources,today=today,action_review_resolver=resolve_action_review) if use_ai else None
            state, review = _reviewed_reply(state,prior,text,replay)
    requested_view=state.pop('view_request',None)
    turn=deepcopy(state['messages'][-2:])
    if report_name and turn and turn[0]['role']=='user':
        turn[0]['report_name']=report_name
    if turn and _matches_clarification(state,turn[-1]):
        turn[-1]['is_clarification']=True
    if read_archive:
        st.session_state['cw_open_analysis'] = dict(read_archive,state=state,
            transcript=[*read_archive['transcript'],*turn])
        st.session_state['cw_next_view'] = requested_view or '결과'
        st.rerun()
    st.session_state['cw_state']=state
    st.session_state['cw_transcript'].extend(turn)
    new_report_result = requested_view==BRIEF_VIEW and state.get('result')!=(prior or {}).get('result')
    if (not requested_view or new_report_result) and state.get('result') and state['result']['kind'] in ('comparison','portfolio','requirements','calendar','capacity'):
        reviews=st.session_state.setdefault('cw_reviews',{})
        revision=str(result_revision(state))
        if review is not None:
            reviews[revision] = review
        keep={revision,*(str(h['revision']) for h in state['history'])}
        st.session_state['cw_reviews']={k:v for k,v in reviews.items() if k in keep}
    elif (not requested_view or new_report_result) and state.get('result') and state['result']['kind']=='pathway' and 'observation_context' not in state['result']:
        from clicomap.reporting.policy_pathways import result as pathway_result
        current=state['result'];context=_policy_context(current['document']['request']['region'])
        state['result']=pathway_result(current['document'],current['adapter_request']['question'],
            current.get('comparison_documents'),current.get('comparison_options'),context)
        if new_report_result and state['meeting_brief']['revision']==result_revision(state):
            state['meeting_brief']['seal'] = state['result']['seal']
    _save_history()
    if requested_view == '대화':
        # The chat input is being consumed before the workspace is rendered.
        # Candidate confirmation needs the chat even if a prior result transition is queued.
        if state.get('joint_input_draft') or state.get('joint_decision_input'):
            st.session_state['cw_next_view']=requested_view
        else:
            st.session_state.setdefault('cw_next_view',requested_view)
        return
    result = state.get('result') if not comparing else None
    guiding = st.session_state.get('cw_guide_active')
    if result and guiding and not requested_view:
        st.session_state.setdefault('cw_guide_first_revision',result_revision(state))
    open_result = result and not guiding and not is_voc_material_result(result)
    st.session_state['cw_next_view']=requested_view or ('결과' if open_result else '대화')
    st.rerun()


@st.cache_data(max_entries=12,show_spinner=False)
def _observed_context(region,dataset_revision,boundary_revision):
    from pathlib import Path
    from clicomap.data_access.paths import DataPaths
    from clicomap.data_access.municipal_context import load_context
    paths=DataPaths(Path(dataset_revision[0]).parent.parent,DataPaths.from_environment().output_root)
    return load_context(region,paths)


def _policy_context(region):
    from clicomap.data_access.paths import DataPaths
    from clicomap.utils.file_revision import file_revision
    from clicomap.planning.municipal_context import unavailable
    paths=DataPaths.from_environment()
    try:context=_observed_context(region,file_revision(paths.processed/'pm25_sgg_daily.parquet'),file_revision(paths.boundary))
    except (OSError,ValueError,KeyError,TypeError):
        context=unavailable(region,'과거 관측 자료의 형식·완결성을 확인하지 못했습니다. 정책 계산과 별도로 자료 점검이 필요합니다.')
    return context


def _capture_review(result,state=None):
    from clicomap.reporting.municipal_brief import create
    context=_policy_context(result['document']['request']['region'])
    from clicomap.assistant.interpretation import create as create_interpretation
    source=calculation_source(state or {},result)
    return create(result,context,create_interpretation(result,(source or {}).get('extraction')))


def _reviewed_reply(state, prior, text, replay):
    """Save a result only after the same evidence can be verified again."""
    from clicomap.assistant.conversation_parse import LABELS
    from clicomap.assistant.conversation_state import retain_turn
    from clicomap.assistant.interpretation import NumericEvidenceMismatch

    result = state['result']
    try:
        return state, _capture_review(result,state)
    except NumericEvidenceMismatch as issue:
        checked = replay() if replay else None
        if checked and checked.get('result') == result:
            try:
                review = _capture_review(result,checked)
            except NumericEvidenceMismatch:
                pass
            else:
                checked['messages'][-1]['content'] += '\n\n입력 확인 · 질문 원문에서 숫자와 단위를 다시 읽어 같은 결과를 확인했습니다.'
                return checked, review
        label = LABELS.get(issue.key,'계산에 쓸 수치')
        prompt = f'이번 질문의 ‘{label}’에 적용할 숫자와 단위를 함께 적어 다시 보내 주세요.'
        if (prior or {}).get('result'):
            prompt += ' 이전 분석은 결과 탭에서 열 수 있어요.'
        held = retain_turn(prior or new_state(),text,prompt)
        held['clarification'] = dict(prompt=prompt,choices=[],reason='숫자와 단위를 원문에서 확인한 뒤 계산합니다.')
        if held.get('route'):
            held['pending_recheck'] = dict(keys=[issue.key],prompt=prompt,origin='model_missing_input')
        return held, None


def _display(value):
    if value is None:return '미산출'
    if type(value) in (int,float):
        if not math.isfinite(value):return '미산출'
        if value==0:return '0'
        return f'{value:,.4g}' if abs(value)<1 else f'{value:,.3f}'.rstrip('0').rstrip('.')
    return str(value)


def _settings():
    from .llm_settings import render as render_settings
    from .theme import render_toggle
    with st.expander('설정과 연구 도구'):
        render_toggle()
        config=render_settings()
        use_ai=st.toggle('AI로 문장 이해',value=True,disabled=config is None,key='cw_use_ai',
            help='AI는 질문의 조건을 구조화합니다. 조건 확인, 계산, 답변과 화면은 시스템의 규칙과 계산 엔진이 처리합니다.')
        st.caption('키 없이도 로컬에서 인식할 수 있는 표현과 공개 기록 조회를 사용할 수 있습니다.')
        st.button('세부 모델·기존 비교 화면 열기',key='cw_open_expert',on_click=_open_specialist,width='stretch')
        header.research_button()
    st.session_state['assistant_llm_connection']=config
    return config,bool(config is not None and use_ai)


def _welcome():
    st.markdown(
        '<section class="cw-hero" aria-labelledby="cw-start-title">'
        '<h1 id="cw-start-title">미세먼지 정책 검토</h1>'
        '<p>우리 지역의 감축 정책을 비교하고 계산에 쓰인 근거를 확인하세요.</p>'
        '</section>', unsafe_allow_html=True)
    with st.container(key='cw_home_sections'):
        examples, guide = st.columns([5, 4], gap='medium')
        with examples:
            render_examples()
        with guide, st.container(key='cw_home_instructions'):
            st.html(
                '<h2>사용법</h2>'
                '<ol class="cw-home-steps">'
                '<li><strong>사업 입력</strong><span>지역과 사업을 적거나 +로 사업보고서를 첨부하세요.</span></li>'
                '<li><strong>조건 확인</strong><span>추가 질문이 나오면 빠진 예산이나 기간을 알려주세요.</span></li>'
                '<li><strong>결과 비교</strong><span>계산에 쓴 값과 출처를 보고 조건을 바꿔 질문하세요.</span></li>'
                '</ol>'
            )
            st.button('예시로 따라 해보기',key='cw_run_practice',type='tertiary',
                      icon=':material/arrow_forward:',on_click=start_guide,args=(True,))


def _browse_resources():
    from clicomap.data_access import boryeong_shutdown, samcheonpo_shutdown
    from clicomap.reporting.policy_effect_validation import PUBLIC_QUESTION

    with st.expander('공개자료 사례'):
        past = dict(EXAMPLES['과거 자료'])
        with st.container(key='cw_public_examples'):
            for key, label, question in (
                ('policy_validation','실제 정책 효과 검증 · 적용·미적용과 관측',PUBLIC_QUESTION),
                ('boryeong_shutdown','보령화력 가동중단 · 배출과 농도 검증',boryeong_shutdown.QUESTION),
                ('shutdown_comparison','보령·삼천포화력 가동중단 · 풍향 검증 비교',samcheonpo_shutdown.QUESTION),
                ('settlement','양평군 소각장 운영 결산 · 2024년',past['실제로 지급한 소각장 운영비']),
                ('road','대전 유성구 도로청소 전후 관측 · 2022년',past['도로청소 전후 현장 측정']),
                ('facility','청주 소각장 처리량·굴뚝 관측 · 2025년 1~2월',past['시설 가동과 월별 굴뚝 관측']),
                ('forecast','강남구 보관 예측과 관측 비교 · 2025년 2월',
                 '2025년 2월 서울 강남구에서 실제 PM2.5 관측이 35 µg/m³를 초과한 날의 보관 예측과 관측을 날짜별로 비교해 주세요.'),
            ):
                st.button(label,key='cw_public_'+key,on_click=_queue_public,args=(question,),type='tertiary',width='stretch')
    _example_sources()


def _queue_public(question):
    _queue(question)
    st.session_state['cw_pending_public'] = True


def _example_sources():
    with st.expander('검토 범위와 예시 출처'):
        section = st.segmented_control('검토 자료', ('검토 범위','예시 출처'), default='검토 범위',
                                       required=True, label_visibility='collapsed', key='cw_reference_section')
        if section == '검토 범위':
            with st.container(height=360, border=False, key='cw_example_scope_list'):
                st.html('<p class="cw-reference-intro">공개자료로 버스·보일러 지원과 산업·도로 사업의 비용 및 효과를 비교할 수 있습니다. '
                        '직접 확보한 단가와 실행 조건도 기간별 계획에 넣을 수 있습니다.</p>')
                _capabilities()
        else:
            with st.container(height=360, border=False, key='cw_example_source_list'):
                _example_budgets()


def _example_budgets():
    st.markdown('[강남구 2025년 저소득층 보일러 지원](https://www.gangnam.go.kr/board/B_000031/1074206/view.do?mid=ID01_0313): 확보 예산 3,600만 원, 가구당 지원 60만 원. 교체비 약 90만 원은 별도 총비용 참고치입니다.')
    st.markdown('[서울시 2025년 운행경유차 배출가스 저감 예산](https://mas.smc.seoul.kr/attach/record/SEOUL/appendix/a11/A0069927.pdf?time=20260621093830): 서울시 전체 여러 세부사업을 합친 편성액 323억 9,600만 원, 10월 실적 249억 6,300만 원. 특정 자치구·버스 사업비가 아닙니다.')
    st.markdown('[서울시 2025년 소규모 세탁소 VOC 저감시설](https://mas.smc.seoul.kr/attach/record/SEOUL/appendix/a11/A0069927.pdf?time=20260621093830): 사업비 4억 8,000만 원 편성(시비 80%·자부담 20%). 지원사업 범위와 실제 집행액은 구분해야 합니다.')
    st.caption('예시의 5억 원과 연차별 1·2·3억 원은 사업 확대를 검토하기 위한 가상 공공지원 예산입니다. 실제 배정·집행액이 아닙니다. 고농도 이틀 대응에는 연간 예산을 임의 배분하지 않습니다.')


def _capabilities():
    rows = ''.join(f'<li><h4>{escape(c["label"])}</h4><p>{escape(c["description"])}</p>'
                   f'<small>{escape(" · ".join(c["outputs"]))}</small></li>' for c in CAPABILITIES)
    st.html(f'<ul class="cw-reference-list">{rows}</ul>')


def _chat_feed(state):
    from clicomap.assistant.grounded_reply import budget_period_recheck

    waiting_for_period = budget_period_recheck(state)
    with st.container(height=320,border=False,key='cw_chat_feed',autoscroll=True):
        transcript=st.session_state.get('cw_open_analysis',{}).get('transcript') if st.session_state.get('cw_open_analysis') else st.session_state.get('cw_transcript')
        messages=transcript or state['messages']
        history = [(saved['revision'],saved['result']) for saved in reversed(state.get('history',[])) if saved.get('result')]
        results = [(result_revision(state),state['result']),*history] if state.get('result') else history
        matched_turns={}
        for i in range(len(messages)-1,0,-1):
            message,previous=messages[i],messages[i-1]
            if message['role']!='assistant' or previous['role']!='user':
                continue
            turn=previous['content'].strip()
            for j,(_,result) in enumerate(results):
                recorded=result.get('adapter_request',{}).get('question') or ''
                if (recorded==turn or recorded.endswith('\n추가 조건: '+turn)) and message['content'].endswith(result['summary']):
                    matched_turns[i]=results.pop(j)
                    break
        question=''
        for i,m in enumerate(messages):
            with st.chat_message(m['role']):
                if m['role']=='assistant':
                    from .answer_presentation import render as render_answer

                    if m.get('is_clarification') or (i==len(messages)-1 and _matches_clarification(state,m)):
                        st.html('<div class="cw-message-purpose">조건 확인</div>')
                    matched = matched_turns.get(i)
                    if matched and waiting_for_period:
                        st.caption(f'이 답변의 계산 기록 #{matched[0]}')
                    render_answer(m['content'],question=question,result=matched[1] if matched else None)
                else:
                    if report_name:=m.get('report_name'):
                        st.html(f'<div class="cw-report-attachment">첨부 PDF · {escape(report_name)}</div>')
                    question=m['content'];st.markdown(m['content'])


def _clarification_choices(state):
    choices=(state.get('clarification') or {}).get('choices',[])
    key=f"cw_choice_{state['revision']}"
    if state.get('route')=='shore_load' and len(choices)>1 and all(
            choice.startswith('2025년 ') for choice in choices):
        selected=st.selectbox('발전소 참고값',choices,index=None,key=key+'_plant',
                              format_func=lambda choice:choice.split(' 공개',1)[0])
        st.button('선택한 참고값 적용',key=key+'_apply',disabled=selected is None,
                  on_click=_queue,args=(selected,))
    else:
        for i,choice in enumerate(choices):
            st.button(choice,key=f'{key}_{i}',on_click=_queue,args=(choice,),width='stretch')


def _chat_actions(state,regions):
    from clicomap.assistant.grounded_reply import PROVIDER_RETRY_ACTION, budget_period_recheck, provider_retry

    clarification=state.get('clarification')
    waiting_for_period = budget_period_recheck(state)
    if not waiting_for_period and (not state.get('result') or clarification or state.get('pending_recheck')):
        render_context(state,regions)
    if provider_retry(state):
        st.button(PROVIDER_RETRY_ACTION,key='cw_provider_retry',on_click=_queue,args=(PROVIDER_RETRY_ACTION,),width='stretch')
    if clarification and (not waiting_for_period or clarification.get('choices')):
        st.caption(clarification['reason'])
        with st.container(key='cw_choices'):
            if clarification.get('choices'):
                guide_step('choices','조건 확인','답변을 읽고 아래에서 적용할 조건을 선택하세요.')
            _clarification_choices(state)
    if state.get('route')=='specialist':
        st.button('같은 질문으로 세부 모델 열기',key='cw_specialist',on_click=_open_specialist,width='stretch')
    if state.get('route')=='forecast':
        if state.get('forecast_context',{}).get('navigate'):
            st.button('예측 모델 비교 화면 열기',key='cw_forecast_models',on_click=_open_forecast_models,width='stretch')
        if state.get('forecast_policy'):
            from clicomap.assistant.forecast_conversation import RESUME
            st.button(RESUME,key='cw_forecast_resume',on_click=_queue,args=(RESUME,),width='stretch')
    elif state.get('route') in ('comparison','portfolio') and not clarification:
        st.button('예산·실행 시점을 나눠 검토',key='cw_open_pathway',on_click=_queue,args=('기간별 실행계획 열기',),width='stretch')
    if state.get('result'):
        st.button('계산 결과 보기',key='cw_show_result',on_click=analysis_sectors.open_view,args=('결과',),width='stretch')


def _guided_followup(state):
    result = state['result']
    complete = guide_followup_complete(state)
    ready_to_draft = not complete and not st.session_state.get('cw_example_draft')
    with st.container(key='cw_guide_conversation'):
        if complete:
            instruction = '같은 대화의 첫 답변과 새 답변을 비교하고 계산 결과를 열어보세요.'
            pair = voc_followup_results(state)
            if pair:
                from clicomap.reporting.voc import display

                before, after = (record['document']['result'].get('conditional_air_voc_change_kg') for record in pair)
                if before is not None and after is not None:
                    comparison = ('첫 답변' if state['history'][-1]['revision']==st.session_state['cw_guide_first_revision']
                                  else '직전 답변')
                    instruction = f'공기방출 VOC 감축량이 {comparison} {display(before)} kg에서 새 답변 {display(after)} kg으로 바뀌었어요.'
                    if before==after:
                        instruction = f'두 답변의 공기방출 VOC 감축량은 {display(after)} kg으로 같아요.'
            guide_step('followup','두 답변 비교하기',instruction)
            if pair:
                render_voc_followup_conditions(*pair)
        elif ready_to_draft:
            guide_step('followup','추가 질문하기','앞에서 입력한 내용을 이어서 사용해요. 바꿀 조건 하나만 물어보세요.')
        with st.container(horizontal=True):
            if ready_to_draft:
                practice = result.get('adapter_request',{}).get('question')==PRACTICE_QUESTION
                st.button('추가 질문 예시 채우기' if practice else '추가 질문 쓰기',key='cw_guide_followup_question',
                          icon=':material/arrow_downward:',type='primary',
                          on_click=draft if practice else focus_composer,args=(PRACTICE_FOLLOWUP,) if practice else ())
            st.button('계산 결과 보기',key='cw_show_result',on_click=analysis_sectors.open_view,args=('결과',))


def _chat(state,regions):
    if not state['messages']:return
    from clicomap.assistant.grounded_reply import budget_period_recheck, period_recheck_record

    with st.container(key='cw_conversation_panes'):
        if st.session_state.get('cw_guide_active') and state.get('result') and not state.get('clarification'):
            if guide_followup_complete(state):
                _guided_followup(state)
                _chat_feed(state)
            else:
                _chat_feed(state)
                _guided_followup(state)
            return
        if budget_period_recheck(state):
            from clicomap.assistant.short_comparison import money_text

            with st.container(border=True,key='cw_budget_period_review'):
                st.markdown('#### 새 계산 조건')
                budget = money_text(state['fields']['budget_million'])
                st.write(f'입력으로 확인한 예산 **{budget}** · 평가 기간 **확인 대기**')
                st.caption('평가 기간이 정해지면 이 예산으로 다시 계산합니다.')
                with st.container(horizontal=True):
                    st.button('기간 입력',key='cw_enter_pending_period',type='primary',on_click=focus_composer)
                    if record := period_recheck_record(state):
                        st.button(f"직전 계산 #{record['revision']} 보기",key='cw_period_previous_result',
                                  on_click=analysis_sectors.open_view,args=('결과',))
            _chat_feed(state)
            _chat_actions(state,regions)
            return
        pair = voc_followup_results(state)
        if pair and not state.get('clarification') and not state.get('pending_recheck'):
            render_voc_followup_conditions(*pair)
            _chat_actions(state,regions)
            _chat_feed(state)
            return
        transcript,review=st.columns([7,3],gap='medium')
        with transcript:_chat_feed(state)
        with review,st.container(key='cw_context_rail',border=True):
            st.html('<h4 class="cw-review-title">현재 검토</h4>')
            _chat_actions(state,regions)


def _interpretation(state):
    from clicomap.assistant.grounded_reply import turn_extraction

    extraction=turn_extraction(state)
    if extraction.get('interpreter') in ('compatible_llm','local_fallback','llm_rejected'):
        with st.expander('해석된 조건과 원문 보기'):
            from clicomap.assistant.conversation_parse import LABELS
            field_names = LABELS
            if state.get('route') == 'coating_oxidizer':
                from clicomap.assistant.coating_oxidizer_intake import LABELS as PROCESS_LABELS

                field_names = {'region_name': '검토 지역', **{key: label for key, (label, _) in PROCESS_LABELS.items()}}
            proposals=extraction.get('proposals',[])
            if state.get('route') == 'voc':
                from .answer_presentation import voc_material_label

                field_names = {key: voc_material_label(label) for key, label in LABELS.items()}
            if state.get('route') == 'solvent_balance':
                from clicomap.assistant.solvent_balance_intake import label

                field_names = {p['key']: label(p['key'])[0] for p in proposals}
            if state.get('route') == 'cooking_program':
                from clicomap.assistant.cooking_program_intake import label

                field_names = {p['key']: label(p['key']) for p in proposals}
            if state.get('route') == 'market_electrification':
                from clicomap.assistant.market_electrification_intake import label

                field_names = {p['key']: label(p['key'])[0] for p in proposals}
            if state.get('route') == 'laundry_voc':
                from clicomap.planning.laundry_voc import SPECS

                field_names = {key: title for key,(title,_) in SPECS.items()}
                field_names.update(mode='검토 항목', region_name='검토 지역', half_sites='회수기 가동 업소 절반')
            if state.get('route') == 'cooking_ventilation':
                from clicomap.assistant.cooking_ventilation_question import FIELD_LABELS
                from clicomap.planning.cooking_ventilation import INPUTS

                field_names={**FIELD_LABELS,**{key:label for key,(label,_) in INPUTS.items()}}
            if state.get('route') == 'alley_policy':
                from clicomap.assistant.alley_policy_question import LABELS
                from clicomap.planning.alley_policy import INPUTS

                field_names={**LABELS,**{key:label for key,(label,_) in INPUTS.items()}}
            if state.get('route') == 'manure_storage':
                from clicomap.assistant.manure_storage_question import SPECIAL
                from clicomap.planning.manure_storage import INPUTS

                field_names={**SPECIAL,**{key:label for key,(label,_) in INPUTS.items()}}
                for proposal in proposals:
                    if proposal['key'].startswith('sites.'):
                        _, code, key = proposal['key'].split('.')
                        field_names[proposal['key']]=f'농가 {code} · {INPUTS[key][0]}'
            if state.get('route') == 'compost_control':
                from clicomap.planning.compost_control import INPUTS
                from clicomap.reporting.compost_control import LABELS

                field_names={**LABELS,**{key:label for key,(label,_) in INPUTS.items()}}
            if state.get('route') == 'asset_lifecycle':
                from clicomap.assistant.asset_lifecycle_intake import label

                field_names = {p['key']: label(p['key']) for p in proposals}
            if state.get('route') == 'cross_endpoint':
                from clicomap.assistant.cross_endpoint_intake import label

                field_names = {p['key']: label(p['key']) for p in proposals}
            if state.get('route') == 'joint_targets':
                from clicomap.assistant.joint_targets_intake import label

                field_names = {p['key']: label(p['key']) for p in proposals}
            if state.get('route') == 'shared_stack':
                from clicomap.assistant.shared_stack_intake import label

                field_names = {p['key']: label(p['key']) for p in proposals}
            if state.get('route') == 'shared_power':
                from clicomap.assistant.shared_power_intake import label

                field_names = {p['key']: label(p['key']) for p in proposals}
            if state.get('route') == 'firm_allocation':
                from clicomap.assistant.firm_allocation_intake import label

            if state.get('route') == 'annual_budget':
                from clicomap.planning.annual_budget import label

            if state.get('route') == 'boundary_traffic':
                from clicomap.planning.boundary_traffic import label

            if state.get('route') == 'shared_asset':
                from clicomap.planning.shared_asset import label

                field_names = {p['key']: label(p['key']) for p in proposals}
            if state.get('route') == 'neighbor_pm':
                from clicomap.planning.neighbor_pm import LABELS

                field_names = LABELS
            if state.get('route') == 'forecast_availability':
                from clicomap.planning.forecast_availability import TIME_LABELS

                field_names = {'region':'예보 대상 지역','target_date':'예보 대상일',
                               'observation_date':'관측 집계일','intent':'자료 시각 확인',**TIME_LABELS}
            if state.get('forecast_context',{}).get('review_display') == 'clock_accuracy':
                field_names = {'region':'평가 지역','review_window':'평가 기간','input_horizon':'자료 마감 시점',
                               'clock_comparison':'비교할 입력 마감','reference':'비교 모형','criteria':'채점 조건'}
            if state.get('history_compare'):
                field_names={'region':'저장 분석 지역','year':'평가 대상 연도','strict':'당시 발표·입력 버전 일치',
                             'thresholds':'농도 기준 변경 확인','view':'저장 분석 비교'}
            if state.get('route') == 'vehicle_funding':
                from clicomap.planning.vehicle_funding import SPECS

                field_names = {key: label for key, (label, _, _) in SPECS.items()}
                field_names.update(place='대상 지역', charger_scope='충전기 시비 부담 범위')
            if state.get('route')=='industry_provenance':
                field_names={'region':'사업장 지역','facility':'비교 시설','species':'물질','annual':'연간 기준',
                             'old_hours':'기준 가동시간','new_hours':'변경 가동시간','cost':'총설치비','years':'평가기간',
                             'reference':'공개 대용값 사용','average':'공개 평균 설치비','linked':'원자료 우선 보기','view':'근거 대조'}
                if state['fields'].get('mode')=='industrial_load':
                    from clicomap.reporting.industrial_load import LABELS

                    field_names.update({key:label for key,(label,_) in LABELS.items()})
                    field_names.update(same_period='비교기간의 길이',proportional='무처리 배출의 가동률 비례',
                                       mass_before_period='기준 배출량 집계 기간',mass_after_period='변경 배출량 집계 기간')
            if proposals:
                field_names={**field_names,'confirmed_choice':'확인한 선택지'}
                if state.get('route') in ('shore_load','shore_berth','shore_priority','port_budget','cargo_equipment','shipyard_dust','stockpile_control','port_truck_queue','port_ice_load','wheelwash','construction_dust','earthwork_support','playground_exposure','recycled_aggregate','sweeping_service','sweeping_trial','road_link_review','flood_cleanup','corridor_restriction','carfree','school_idling','coal_emissions','backup_power','rice_ammonia','participation_cases','transit_demand','annual_activity'):
                    field_names.update((row['key'], row['key']) for row in proposals)
                labels={'accepted':'원문 대조 통과','ignored':'적용하지 않음','rejected':'대조 불일치','omitted':'AI가 입력을 누락함'}
                st.dataframe([dict(항목=field_names.get(p.get('key'),p.get('key') if state.get('route')=='regional_iam' else '지원 범위 밖 항목'),제안값=_display(p.get('value')),
                    근거문구=p.get('quote',''),검토결과=labels.get(p.get('status'),''),이유=p.get('reason','')) for p in proposals],hide_index=True,width='stretch')
            if extraction.get('interpreter') == 'llm_rejected':
                st.caption('AI가 반환한 조건을 원문과 대조하지 못해 이번 변경을 적용하지 않았습니다. 조건을 다시 확인해 주세요.')
            if extraction.get('confirmed_choice'):
                st.caption('AI가 이번 답변을 직전에 제시한 선택지에 연결했습니다. 확인한 조건으로 계산 엔진을 실행합니다.')
            elif extraction.get('interpreter') in ('compatible_llm','local_fallback') and not extraction.get('ai_updates'):
                st.caption('계산에 쓴 조건은 질문과 기존 확인 기록에서 가져왔습니다.')
            st.caption('AI 응답 수신과 조건 채택은 별개입니다. 원문·단위 대조를 통과한 값과 사용자가 확인한 조건만 계산에 연결합니다.')


def _open_specialist():
    st.session_state['cw_expert']=True
    st.session_state['cw_expert_prepare']=bool(st.session_state.get('cw_state',{}).get('question'))


def _open_forecast_models():
    st.session_state.update(cw_next_view='내일 농도',outlook_tab='채택 모형 검증',
                            outlook_compare_view='미세조정 검토',outlook_open_models=True)


def _verified_exports(result):
    if result.get('kind')=='pathway':
        from .pathway_result_cache import bundle
        return bundle(result)
    if result.get('kind')=='forecast_review':
        from .verified_export_cache import forecast_bundle
        return forecast_bundle(result)
    return exports(result)


def _downloads(result,prefix='cw',review=None,back=False,resume_policy=False,*,verified_bundle=None,panel=None,inline=False):
    if verified_bundle is not None:bundle=verified_bundle
    elif review is not None:
        from clicomap.reporting.municipal_brief import exports as brief_exports
        if review['result']!=result:raise ValueError('현재 계산과 종합 검토 기록이 다릅니다.')
        bundle=brief_exports(review)
    else:bundle=_verified_exports(result)
    with panel if panel is not None else nullcontext():
        with st.container(key=prefix+'_exports'):
            with nullcontext() if inline else st.popover('보고서·데이터 저장', icon=':material/download:'):
                table_label = '결과 표 저장'
                if result['document'].get('case_ids')==['cheongju_incinerator_days']:
                    from .cheongju_incinerator_case import DAILY_TABLE, render_daily_csv

                    if raw_rows := result['tables'].get(DAILY_TABLE):
                        render_daily_csv(raw_rows, key=prefix+'_daily_csv', show_scope=True)
                        table_label = '검토 기록 CSV (집계·근거 포함)'
                st.download_button('보고서 받기',bundle['html'],'policy-review.html','text/html',key=prefix+'_html',width='stretch',on_click='ignore')
                st.download_button(table_label,bundle['csv'],'policy-results.csv','text/csv',key=prefix+'_csv',width='stretch',on_click='ignore')
                st.download_button('계산 조건 저장',bundle['json'],'policy-calculation.json','application/json',key=prefix+'_json',width='stretch',on_click='ignore')
                if inline or panel is not None or result['kind']=='voc':
                    from clicomap.assistant.meeting_brief_question import OPEN

                    st.button('회의용 한 장 보기',on_click=_queue,args=(OPEN,),key=prefix+'_meeting_brief',width='stretch')
        if back:
            if resume_policy:
                from clicomap.assistant.forecast_conversation import RESUME

                st.button(RESUME,key='cw_forecast_resume',on_click=_queue,args=(RESUME,),width='stretch')
            render_followups(result['kind'])


def _result(result,review=None,*,resume_policy=False,replay_focus=None,replay_comparison=None,replay_choice=None,replay_clock=None,tradeoff=None,report_panel=None,clarification=None,emission_scope=None,case_change_notice=None,result_actions=None):
    downloads = partial(_downloads, panel=report_panel)
    if result['kind']=='calendar_count':
        validate_result(result)
        st.subheader(result['title'])
        st.caption(result['summary'])
        for column, metric in zip(st.columns(3),result['metrics'],strict=True):
            column.metric(metric['label'],f"{metric['value']:,}일")
        with st.expander('요일별 일수와 제외일'):
            st.dataframe(result['rows'],hide_index=True,width='stretch',row_height=26)
            if excluded:=result['document']['work']['excluded_days']:
                st.caption('지정한 제외일 · '+', '.join(excluded))
        downloads(result,back=True)
        return
    if result['kind']=='emergency_response':
        from .emergency_response import render as render_emergency

        validate_result(result)
        render_emergency(result)
        downloads(result,back=True)
        return
    if result['kind'] in ('freight_electrification','school_bus_transition','bus_lifecycle','delivery_moto','sweeper_transition','forklift_priority','excavator_upgrade','quarry_transport','pump_replacement','coal_transfer','transit_evidence','parking_demand','commute_cycling','bus_priority','tourist_shuttle','home_retrofit','kerosene_heatpump','boiler_rollout','wood_heating','gas_connection','classroom_ventilation','building_hvac','seasonal_heating','community_air','school_exposure','printing_voc','carbon_replacement'):
        from .worked_assessment import render

        validate_result(result)
        render(result)
        downloads(result,back=True)
        return
    if result['kind']=='lez_window':
        from .lez_window import render as render_lez

        validate_result(result)
        render_lez(result)
        downloads(result,back=True)
        return
    if result['kind']=='policy_scope_review':
        from .compact_review_board import policy_scope_review

        policy_scope_review(result)
        downloads(result,back=True)
        return
    if result['kind']=='policy_lineage':
        from .compact_review_board import policy_lineage

        policy_lineage(result)
        downloads(result,back=True)
        return
    if result['kind']=='facility_evidence':
        from .compact_review_board import facility_evidence

        facility_evidence(result)
        downloads(result,back=True)
        return
    if result['kind']=='forecast_reply_audit':
        from .compact_review_board import forecast_reply_audit

        forecast_reply_audit(result)
        downloads(result,back=True)
        return
    if result['kind']=='policy_evidence_scope':
        from .compact_review_board import policy_evidence_scope

        policy_evidence_scope(result)
        downloads(result,back=True)
        return
    if result['kind']=='city_boiler_capacity':
        from .compact_review_board import city_boiler_capacity as render_capacity

        render_capacity(result)
        downloads(result,back=True)
        return
    if result['kind']=='local_observations':
        from .local_evidence_result import observations

        observations(result)
        downloads(result,back=True)
        return
    if result['kind']=='policy_window':
        from .policy_window_result import render as render_policy_window

        render_policy_window(result)
        downloads(result,back=True)
        return
    if result['kind']=='annual_budget':
        from .annual_budget_result import render as render_annual_budget

        render_annual_budget(result)
        return
    if result['kind']=='boundary_traffic':
        from .boundary_traffic_result import render as render_boundary_traffic

        render_boundary_traffic(result)
        return
    if result['kind']=='shared_asset':
        from .shared_asset_result import render as render_shared_asset

        render_shared_asset(result)
        return
    if result['kind']=='neighbor_pm':
        from .neighbor_pm_result import render as render_neighbor_pm

        render_neighbor_pm(result)
        return
    if result['kind']=='forecast_availability':
        from .forecast_availability_result import render as render_forecast_availability

        render_forecast_availability(result)
        return
    if result['kind']=='firm_allocation':
        from .firm_allocation_result import render as render_firm_allocation

        render_firm_allocation(result)
        downloads(result,back=True)
        return
    if result['kind']=='shared_power':
        from .shared_power_result import render as render_shared_power

        render_shared_power(result)
        downloads(result,back=True)
        return
    if result['kind']=='shared_stack':
        from .shared_stack_result import render as render_shared_stack

        render_shared_stack(result)
        downloads(result,back=True)
        return
    if result['kind']=='joint_targets':
        from .joint_targets_result import render as render_targets

        render_targets(result,case_change_notice=case_change_notice)
        downloads(result,back=True)
        return
    if result['kind']=='cross_endpoint':
        from .cross_endpoint_result import render as render_endpoints

        render_endpoints(result)
        downloads(result,back=True)
        return
    if result['kind']=='asset_lifecycle':
        from .asset_lifecycle_result import render as render_lifecycle

        render_lifecycle(result)
        downloads(result,back=True)
        return
    if result['kind']=='cooking_program':
        from .cooking_program_result import render as render_cooking

        render_cooking(result)
        downloads(result,back=True)
        return
    if result['kind']=='alley_policy':
        from .alley_policy_result import render as render_alley

        render_alley(result)
        downloads(result,back=True)
        return
    if result['kind']=='manure_storage':
        from .manure_storage_result import render as render_storage

        render_storage(result)
        downloads(result,back=True)
        return
    if result['kind']=='compost_control':
        from .compost_control_result import render as render_compost

        render_compost(result)
        downloads(result,back=True)
        return
    if result['kind']=='cooking_ventilation':
        from .cooking_ventilation_result import render as render_ventilation

        render_ventilation(result)
        downloads(result,back=True)
        return
    if result['kind']=='laundry_voc':
        from .laundry_voc_result import render as render_laundry

        render_laundry(result)
        downloads(result,back=True)
        return
    if result['kind']=='market_electrification':
        from .market_electrification_result import render as render_market

        render_market(result)
        downloads(result,back=True)
        return
    if result['kind']=='solvent_balance':
        from .solvent_balance_result import render as render_solvent

        render_solvent(result)
        downloads(result,back=True)
        return
    if result['kind']=='coating_oxidizer':
        from .coating_oxidizer_result import render as render_coating

        render_coating(result)
        downloads(result,back=True)
        return
    if result['kind']=='exhaust_balance':
        from .exhaust_balance_result import render as render_exhaust

        render_exhaust(result,clarification=clarification)
        downloads(result,back=True)
        return
    if result['kind']=='road_hourly_case':
        from .road_hourly_result import render as render_hourly

        render_hourly(result)
        downloads(result,back=True)
        return
    if result['kind']=='road_cleaning_study':
        from .road_cleaning_study_result import render as render_cleaning_study

        render_cleaning_study(result,actions=result_actions)
        downloads(result,back=True)
        return
    if result['kind']=='sasang_road_review':
        from .sasang_road_result import render as render_sasang

        render_sasang(result)
        downloads(result,back=True)
        return
    if result['kind']=='jeju_dust_review':
        from .jeju_dust_result import render as render_jeju

        render_jeju(result)
        downloads(result,back=True)
        return
    if result['kind']=='gangneung_fire_review':
        from .gangneung_fire_result import render as render_gangneung

        render_gangneung(result)
        downloads(result,back=True)
        return
    if result['kind']=='road_observation':
        from .road_observation_result import render as render_observation

        render_observation(result)
        downloads(result,back=True)
        return
    if result['kind']=='road_treatment':
        from .road_treatment_result import render as render_treatment

        render_treatment(result)
        downloads(result,back=True)
        return
    if result['kind']=='stack_mass' and result['tables'].get('계산식에 사용한 전후 값'):
        validate_result(result)
        st.subheader(result['title'])
        st.caption('입력한 각 기간의 농도·유량·가동시간으로 계산한 굴뚝 배출량입니다.')
        before, after, difference, *other = result['metrics']
        direction = '감소' if difference['value']>=0 else '증가'
        values = [('교체 전',before['value'],'kg'),('교체 후',after['value'],'kg'),
                  ('배출량 차이',abs(difference['value']),f'kg {direction}' if difference['value'] else 'kg')]
        for col,(label,value,unit) in zip(st.columns(3),values,strict=True):
            col.metric(label,f'{value:,.4g} {unit}')
        if before['value']>0 and difference['value']:
            st.caption(f"교체 전 배출량 대비 {abs(difference['value']/before['value']):.1%} {direction}했습니다.")
        for metric in other:
            st.caption(f"{metric['label']} · {metric['value']:,.4g} {metric['unit']}")
        downloads(result,back=True)
        return
    if result['kind'] in ('industrial_waste_heat','waste_heat','waste_diversion','maintenance_review','furnace_trial','industrial_capture','vapor_recovery','stack_mass','stack_coverage','coal_emissions','backup_power','rice_ammonia','facility_ranking','burner_priority','traffic_compliance','capss_basis','regional_traffic','industrial_city','joint_day_budget','maintenance_support','transport_cost','vehicle_funding','shore_load','shore_berth','shore_priority','port_budget','cargo_equipment','shipyard_dust','stockpile_control','port_truck_queue','port_ice_load','wheelwash','construction_dust','earthwork_support','playground_exposure','recycled_aggregate','sweeping_service','sweeping_trial','road_link_review','flood_cleanup','corridor_restriction','carfree','school_idling','shore_cost_boundary','shore_utilization','road_distance_range','voc_sensitivity','participation_cases','transit_demand','transit_shift','transit_emission','annual_activity'):
        from clicomap.assistant.transit_extension_results import format_value as display_transit_value
        from clicomap.planning.school_idling import number as display_school_value
        from clicomap.reporting.shore_cost_boundary import format_value as display_shore_cost

        validate_result(result)
        st.subheader(result['title'])
        st.caption(result['summary'])
        visible_metrics = result['metrics']
        if result['kind']=='backup_power':
            work = result['document']['work']
            if (pure:=work.get('pure')) and (hybrid:=work.get('hybrid')):
                missed = (display_shore_cost(option['unserved']) for option in (pure,hybrid))
                pure_gap,hybrid_gap = missed
                st.caption(f'정전 중 필수 전력 미공급 · 태양광·배터리 {pure_gap} kWh → 경유 병행 {hybrid_gap} kWh')
        if result['kind']=='industrial_waste_heat':
            from clicomap.reporting.industrial_waste_heat import ordered_labels

            by_label = {metric['label']:metric for metric in visible_metrics}
            visible_metrics = [by_label[label] for label in ordered_labels(result) if label in by_label][:3]
        if result['kind']=='waste_heat':
            from clicomap.reporting.waste_heat import ordered_labels

            by_label = {metric['label']:metric for metric in visible_metrics}
            visible_metrics = [by_label[label] for label in ordered_labels(result) if label in by_label][:3]
        if result['kind']=='waste_diversion':
            from clicomap.reporting.waste_diversion import LABELS, ordered_keys

            requested = ordered_keys(result['adapter_request']['fields'],result['document']['work'])
            by_label = {metric['label']:metric for metric in visible_metrics}
            visible_metrics = [by_label[LABELS[key][0]] for key in requested[:3]]
        if result['kind']=='maintenance_review' and result['document']['mode']=='dropout':
            from clicomap.reporting.maintenance_review import LABELS

            headline = {LABELS[key][0] for key in ('remaining','cost_difference','downtime_difference','new_program')}
            visible_metrics = [metric for metric in visible_metrics if metric['label'] in headline]
        if result['kind']=='furnace_trial':
            from clicomap.reporting.furnace_trial import LABELS, MASS_KEYS

            mass_labels = {LABELS[key] for key in MASS_KEYS}
            mass_metrics = [metric for metric in visible_metrics if metric['label'] in mass_labels]
            visible_metrics = mass_metrics or visible_metrics[:3]
        if result['kind']=='vapor_recovery':
            from clicomap.reporting.vapor_recovery import LABELS

            work = result['document']['work']
            if 'net_operation' in work:
                headline = (LABELS['revenue'],LABELS['opex'],LABELS['net_operation'])
                visible_metrics = [metric for metric in visible_metrics if metric['label'] in headline]
            else:
                visible_metrics = visible_metrics[:3]
        if result['kind'] == 'vehicle_funding' and len(visible_metrics) > 3:
            visible_metrics = [visible_metrics[0], *visible_metrics[-2:]]
        if result['kind']=='shore_load' and result['document'].get('grid_sox'):
            first_view = ('육상전력 사용량', 'NOx 순감축', '전력 공급 SOx', 'SO₂ 기준 순감축')
            visible_metrics = [metric for label in first_view for metric in visible_metrics if metric['label']==label]
        if result['kind']=='stockpile_control':
            work = result['document']['work']
            first_view = (('감회로 절약한 총사업비','감회 시 줄어드는 직접 PM10 누적 감축','다우기 감회 후 살수 횟수')
                          if work['reduced'] else ('덮개 총사업비','기준 살수 총사업비','덮개 직접 PM10 누적 감축'))
            by_label = {metric['label']:metric for metric in visible_metrics}
            visible_metrics = [by_label[label] for label in first_view if label in by_label] or visible_metrics[:3]
        if result['kind']=='shipyard_dust' and len(visible_metrics)>3:
            visible_metrics = [*visible_metrics[:2],visible_metrics[-1]]
        if result['kind']=='port_truck_queue':
            from clicomap.reporting.port_truck_queue import columns, summary_columns

            _,_,first_outputs = summary_columns(result,columns(result))
            by_label = {metric['label']:metric for metric in visible_metrics}
            visible_metrics = [by_label[item.label] for item in first_outputs if item.label in by_label][:3]
        if result['kind']=='port_ice_load':
            from clicomap.reporting.port_ice_load import first_labels

            by_label = {metric['label']:metric for metric in visible_metrics}
            ordered = first_labels(result['adapter_request']['fields']['mode'])
            visible_metrics = ([by_label[label] for label in ordered if label in by_label] or visible_metrics)[:3]
        if result['kind']=='wheelwash':
            from clicomap.reporting.wheelwash import priorities

            mode = result['adapter_request']['fields']['mode']
            ordered = priorities(mode)
            by_label = {metric['label']:metric for metric in visible_metrics}
            visible_metrics = [by_label[label] for label in ordered if label in by_label]
            # Put a capacity shortfall among the visible summary figures.
            shared = result['document']['work']['shared_ok']
            if mode=='compare' and shared is False:
                metric = by_label['공용 시간당 처리 여력']
                visible_metrics = [metric,*[row for row in visible_metrics if row is not metric]]
            visible_metrics=visible_metrics[:3]
        if result['kind'] in ('corridor_restriction','carfree','school_idling'):
            visible_metrics = visible_metrics[:3]
        public_stack = 'history_steps' in result['document'] or 'western_proof' in result['document']
        dispatch_rows = result['document'].get('dispatch_rows',[])
        operation_work = result['document'].get('operation_work')
        if operation_work:
            visible_metrics = [metric for metric in visible_metrics if metric['unit']=='MWh']
        if dispatch_rows:
            leaders = {(month,species) for species,rank in result['document']['dispatch_rankings'].items()
                       for month in rank['months']}
            preferred = {f"{row['month']}월 {row['species']} 순감축" for row in dispatch_rows
                         if (row['month'],row['species']) in leaders}
            visible_metrics = ([metric for metric in visible_metrics if metric['label'] in preferred] or visible_metrics)[:3]
        if public_stack:
            preferred = ('배출 원단위',) if any(metric['unit']=='kg/GWh' for metric in visible_metrics) else ('실적 차이','시나리오 감축')
            visible_metrics = [metric for metric in visible_metrics if any(tag in metric['label'] for tag in preferred)] or visible_metrics
        metrics_per_row=(2 if result['document'].get('evaluation')=='emission_threshold' else 3) if result['kind']=='transit_emission' else max(1,len(visible_metrics))
        if public_stack or result['kind'] in ('shore_priority','port_budget','cargo_equipment','shipyard_dust','stockpile_control','port_truck_queue','port_ice_load','wheelwash','construction_dust','earthwork_support','playground_exposure','recycled_aggregate','sweeping_service','sweeping_trial','road_link_review','flood_cleanup','corridor_restriction','carfree','school_idling'):
            metrics_per_row = min(metrics_per_row,3)
        for start in range(0,len(visible_metrics),metrics_per_row):
            metrics=visible_metrics[start:start+metrics_per_row]
            for col, metric in zip(st.columns(len(metrics)), metrics):
                value = metric['value']
                shown = (f'{value:,.4g}' if result['kind']=='stack_mass' else display_transit_value(value)
                         if result['kind'] in ('transit_shift','transit_emission') else display_school_value(value)
                         if result['kind']=='school_idling' else display_shore_cost(value)
                         if result['kind'] in ('industrial_waste_heat','waste_heat','waste_diversion') else display_shore_cost(value)
                         if result['kind'] in ('shore_cost_boundary','shore_utilization','shore_berth','shore_priority','port_budget','cargo_equipment','shipyard_dust','stockpile_control','port_truck_queue','port_ice_load','wheelwash','construction_dust','earthwork_support','playground_exposure','recycled_aggregate','sweeping_service','sweeping_trial','road_link_review','flood_cleanup','corridor_restriction','carfree','coal_emissions','backup_power') else _display(value))
                col.metric(metric['label'], shown+' '+metric['unit'], help=metric['basis'])
        steps, evidence=st.tabs(['계산 과정','자료·해석 범위'])
        with steps:
            st.caption(result['document']['method'])
            if result['kind']=='industrial_waste_heat' and result['document']['focus']=='allocation':
                if shares:=result['tables'].get('같은 열원에서 사용처별 배분'):
                    st.bar_chart(shares,x='회수율',y='배분 상한 (MW)',color='사용처',stack=True,height=160)
            if result['kind']=='waste_heat' and result['document']['focus']!='ledger':
                work = result['document']['work']
                chart = [
                    {'날짜':row['date'],'경로':label,'열량 (MWh)':row[key]}
                    for row in work['days'] for key,label in (('demand','수영장 수요'),
                                                              ('base_potential','기준 대체 가능'),
                                                              ('alt_potential','비교 대체 가능'))
                    if row.get(key) is not None
                ]
                if chart and 'base' in work:
                    st.line_chart(chart,x='날짜',y='열량 (MWh)',color='경로',height=160)
            if result['kind']=='waste_diversion' and result['document']['focus']=='emissions':
                work = result['document']['work']
                source_delta = [
                    {'배출 위치':label,'변화 (kg)':sign*work[key]}
                    for key,label,sign in (('avoided_emissions','관내 소각',-1),
                                           ('destination_emissions','외부 처리',1),('road_emissions','도로 왕복',1))
                    if key in work
                ]
                if source_delta:
                    st.bar_chart(source_delta,x='배출 위치',y='변화 (kg)',height=165)
            if result['kind']=='industrial_capture' and (mass_flow:=result['document']['flow_chart']):
                st.bar_chart(mass_flow,x='대안',y='kg/년',color='경로',stack=True,height=175)
            if result['kind']=='furnace_trial' and (monthly:=result['document']['comparison_chart']):
                st.bar_chart(monthly,x='월',y='kg',color='항목',stack=False,height=185)
            if result['kind']=='maintenance_review' and (months:=result['document']['monthly']):
                channels = [key for key in ('남은 업체의 부담 (원/곳)','남은 업체의 정지일 (일/곳)')
                            if any(row[key] is not None for row in months)]
                if channels:
                    for col,key in zip(st.columns(len(channels)),channels):
                        col.bar_chart([row for row in months if row[key] is not None],x='월차',y=key,height=160)
            if dispatch_rows:
                series = [{'시행 월':f"{row['month']}월",'물질':row['species'],'순감축 (kg)':row['avoided_kg']} for row in dispatch_rows]
                st.bar_chart(series,x='시행 월',y='순감축 (kg)',color='물질',stack=False,height=185)
            if replacement_rows:=result['document'].get('replacement_rows'):
                values = [('석탄발전 변화','local_kg',-1),('대체발전 변화','added_kg',1),('전국 순변화','net_kg',-1)]
                series = [{'물질':row['species'],'범위':label,'배출 증감 (kg)':row[key]*sign}
                          for row in replacement_rows for label,key,sign in values if row[key] is not None]
                if series:
                    st.bar_chart(series,x='물질',y='배출 증감 (kg)',color='범위',stack=False,height=185)
            if operation_work and result['document']['operation_proof']:
                series = [{'물질':row['species'],'대안':label,'굴뚝 순감축 (kg)':row[key]}
                          for row in operation_work['rows'] for key,label in (('part_kg','출력 제한'),('stop_kg','정지·재가동'))
                          if row[key] is not None]
                if series:
                    st.bar_chart(series,x='물질',y='굴뚝 순감축 (kg)',color='대안',stack=False,height=185)
            for table, rows in result['tables'].items():
                if result['kind']=='stockpile_control' and table=='포항 관측소 월별 강수일수 평년값' or result['kind']=='port_truck_queue' and table=='공개 관측 범위':
                    continue
                if result['kind']=='corridor_restriction' and (table!='계산 과정' or not rows):
                    continue
                if result['kind']=='carfree' and (table not in ('계산 과정','도로별 구분') or not rows):
                    continue
                if result['kind']=='school_idling' and table!='계산 과정':
                    continue
                if result['kind'] in ('industrial_waste_heat','waste_heat','waste_diversion','maintenance_review','furnace_trial','backup_power','shore_priority','port_budget','cargo_equipment','shipyard_dust','stockpile_control','port_truck_queue','port_ice_load','wheelwash','construction_dust','earthwork_support','playground_exposure','recycled_aggregate','sweeping_service','sweeping_trial','road_link_review','flood_cleanup','corridor_restriction','carfree','school_idling'):
                    st.caption(table)
                st.dataframe(rows, hide_index=True, width='stretch', row_height=26)
        with evidence:
            for note in result['limitations']:st.caption(note)
            if result['kind']=='school_idling' and (hours:=result['tables'].get('시각별 신고 처리 건수')):
                st.bar_chart(hours,x='시작 시각',y='건수',height=190)
            if result['kind']=='stockpile_control' and (rain := result['tables'].get('포항 관측소 월별 강수일수 평년값')):
                st.caption('포항 관측소 월별 강수일수 평년값')
                st.dataframe(rain,hide_index=True,width='stretch',row_height=26)
            if result['kind']=='port_truck_queue':
                st.caption('공개 관측 범위')
                st.dataframe(result['tables']['공개 관측 범위'],hide_index=True,width='stretch',row_height=26)
            if result['kind']=='corridor_restriction':
                for title in ('일별 관측과 결측','과거 관측 유효일'):
                    if rows:=result['tables'].get(title):
                        st.caption(title)
                        st.dataframe(rows,hide_index=True,width='stretch',row_height=26)
            for source in result['document']['source_snapshot']['sources']:st.link_button(source['title'],source['url'])
        downloads(result,back=True)
        return
    replay=result['document'].get('policy_replay',{}) if result['kind']=='forecast_review' else {}
    if replay and ('actions' in replay.get('request',{}) or 'comparison' in replay or 'clock_review' in replay or replay_focus or replay_comparison or replay_choice or replay_clock):
        from .regional_forecast_answer import render_replay
        bundle=_verified_exports(result)
        render_replay(result,focus=replay_focus,comparison=replay_comparison,choice=replay_choice,clock=replay_clock)
        view = replay_choice or {}
        if not any(view.get(key) for key in ('budget_goal', 'rule_comparison', 'forecast_vote', 'action_rule_review', 'response_weight', 'forecast_operation_pair', 'frontier_scope', 'clock_scope')):
            downloads(result,back=True,resume_policy=resume_policy,verified_bundle=bundle)
        return
    if result['kind']=='forecast_review':
        from .forecast_review_answer import render as render_review
        render_review(result,actions=result_actions,
                      open_conditions=partial(analysis_sectors.open_view,'조건·근거'))
        downloads(result,back=True,resume_policy=resume_policy)
        return
    if result['kind']=='forecast':
        from .forecast_answer import render as render_forecast
        render_forecast(result)
        downloads(result,back=True,resume_policy=resume_policy)
        return
    if result['kind']=='regional_iam':
        validate_result(result)
        from .compact_regional_iam import render_result
        render_result(result)
        downloads(result,back=True)
        return
    if result['kind']=='pathway':
        from .policy_pathway_workspace import render_result
        render_result(result);downloads(result,back=True)
        return
    if result['kind']=='industry_reference':
        from .industrial_reference_result import render as render_reference
        render_reference(result)
        downloads(result,back=True)
        return
    if result['kind']=='industry_provenance':
        from .industrial_provenance_result import render as render_provenance

        render_provenance(result,clarification=clarification)
        downloads(result,back=True)
        return
    if result['kind'] == 'incinerator_reference':
        from .incinerator_reference_result import render as render_incinerator
        render_incinerator(result,actions=result_actions)
        downloads(result, back=True)
        return
    if result['kind'] in ('shore','voc'):
        validate_result(result)
        from .compact_domain_result import render as render_domain
        render_domain(result,actions=result_actions);downloads(result,back=True)
        return
    if result['kind']=='capacity':
        from .compact_review_board import capacity as render
        if review is None:review=_capture_review(result,st.session_state.get('cw_state'))
        if review['result']!=result:raise ValueError('지원 물량과 검토 기록이 다릅니다.')
        render(review,actions=result_actions);downloads(result,review=review,back=True)
        return
    if result['kind']=='calendar':
        from .compact_review_board import calendar as render
        if review is None:review=_capture_review(result,st.session_state.get('cw_state'))
        if review['result']!=result:raise ValueError('달력 평가와 검토 기록이 다릅니다.')
        render(review);downloads(result,review=review,back=True)
        return
    if result['kind']=='requirements':
        from .compact_review_board import requirements as render
        if review is None:review=_capture_review(result,st.session_state.get('cw_state'))
        if review['result']!=result:raise ValueError('필요 지원규모와 검토 기록이 다릅니다.')
        render(review);downloads(result,review=review,back=True)
        return
    if result['kind']=='portfolio':
        from .adaptive_result_board import render as render_portfolio
        if review is None:review=_capture_review(result,st.session_state.get('cw_state'))
        if review['result']!=result:raise ValueError('현재 실행 정책 계산과 검토 기록이 다릅니다.')
        render_portfolio(review,compact=True,open_policy=_queue)
        downloads(result,review=review,back=True)
        return
    if result['kind']=='comparison':
        from clicomap.assistant.integrated_policy_tradeoff_question import OPEN, supports
        if tradeoff:
            from .integrated_policy_tradeoff_view import render as render_tradeoff

            validate_result(result)
            render_tradeoff(result['document'],tradeoff,_queue)
            return
        from .adaptive_result_board import render as render_board
        if review is None:review=_capture_review(result,st.session_state.get('cw_state'))
        if review['result']!=result:raise ValueError('현재 계산과 종합 검토 기록이 다릅니다.')
        render_board(review,compact=True,open_tradeoff=(lambda:_queue(OPEN)) if supports(result) else None,
                     emission_scope=emission_scope)
        downloads(result,review=review,back=True)
        return
    validate_result(result)
    st.markdown('<div class="cw-answer"><span class="cw-basis">'+('공개 기록과 산술 유도' if result['kind']=='shore' else '명시한 조건의 계산')+'</span><h2>'+escape(result['title'])+'</h2><p>'+escape(result['summary'])+'</p></div>',unsafe_allow_html=True)
    metrics=result['metrics']
    if not result.get('stages'):
        cols=st.columns(2 if len(metrics)>3 else min(3,len(metrics)))
        for i,m in enumerate(metrics):cols[i%len(cols)].metric(m['label'],_display(m['value'])+(' '+m['unit'] if m['value'] is not None else ''),help=m['basis'])
    for title in sorted(result.get('tables',{}),key=lambda name:0 if name.startswith('물질별') else 1):
        rows=result['tables'][title]
        st.subheader(title)
        table=pd.DataFrame(rows)
        if title.startswith('물질별'):
            for column in table.columns:
                if column!='물질':table[column]=table[column].map(lambda value:_display(None if pd.isna(value) else value))
        st.dataframe(table,hide_index=True,width='stretch')
    if result.get('stages'):
        st.caption('NOx·SOx·PM2.5·VOC·NH3·CO·PM10·TSP·BC를 함께 확인합니다. 양수는 감축, 음수는 증가, 미산출은 효과 미평가 또는 자료 부족입니다.')
    if result.get('curve'):
        df=pd.DataFrame(result['curve'])
        if {'time_h','base_ug_m3','policy_ug_m3'}<=set(df):
            fig=go.Figure()
            for key,label,color in [('base_ug_m3','기준','#98a6ad'),('policy_ug_m3','대안',palette()['accent'])]:
                fig.add_scatter(x=df.time_h,y=df[key],name=label,mode='lines',line=dict(color=color,width=3))
            fig.update_layout(height=300,xaxis_title='경과 시간 (h)',yaxis_title='실내 PM2.5 (µg/m³)',margin=dict(l=20,r=20,t=24,b=20))
            st.plotly_chart(style_fig(fig),width='stretch',key='cw_curve')
            st.caption('입력 조건에 대한 모델 곡선입니다. 실제 측정 시계열과 구분합니다.')
    if result['rows']:
        with st.expander('물질별 결과와 근거' if result.get('stages') else '상세 결과 표',expanded=result['kind']=='comparison' and not result.get('stages')):
            st.dataframe(result['rows'],hide_index=True,width='stretch',column_config={
                'NOx감축_t':st.column_config.NumberColumn('NOx 감축량 (t)',format='%.3f'),
                '총지출_백만원':st.column_config.NumberColumn('총지출 (백만원)',format='%.2f'),
                '순현재비용_백만원':st.column_config.NumberColumn('순현재비용 (백만원)',format='%.2f'),
                '감축t당_백만원':st.column_config.NumberColumn('감축량당 비용 (백만원/t)',format='%.4g')})
    if result.get('stages'):
        with st.expander('통합평가 연결 상태'):
            labels=dict(emissions='배출',concentration='농도',exposure='노출',health='건강',welfare='후생·비용')
            st.dataframe([dict(단계=labels[s['stage']],상태='조건부 계산' if s['status']=='conditional_complete' else '부분 계산' if s['status']=='partial' else '미연결',필요_근거=s['reason']) for s in result['stages']],hide_index=True,width='stretch')
            from clicomap.planning.integrated_policy import joint_model_request
            import json
            st.download_button('공동 농도모형 전달 자료',json.dumps(joint_model_request(result['document']),ensure_ascii=False,indent=2),
                'joint-model-request.json','application/json',key='cw_joint_request')
    st.caption(result['limitations'][-1])
    downloads(result,back=True)


def _condition_summary(result):
    from .answer_presentation import calculation_inputs

    rows = result['inputs']
    public_case = next((row for row in rows if row['label'] == '별도로 선택한 공개 사례'), None)
    if result['kind'] == 'regional_iam' and public_case:
        inputs = [('계산에 적용한 공개 사례', public_case['value'])]
        if result['document'].get('sensitivity'):
            changed=rows[-1]
            inputs.append((changed['label'],f"{_display(changed['value'])} {changed['unit']} · 사용자 가정"))
    else:
        inputs = calculation_inputs(result) or [
            (row['label'], ' '.join(filter(None, (_display(row['value']), row.get('unit')))))
            for row in rows if row.get('value') is not None
        ][:3]
    if inputs:
        facts = ''.join(f'<div><dt>{escape(label)}</dt><dd>{escape(value)}</dd></div>' for label, value in inputs)
        st.html(f'<dl class="cw-condition-summary">{facts}</dl>')


def _condition_input_table(result):
    if result['kind']=='regional_iam' and result['document'].get('context',{}).get('mode')=='project':
        facts = ''.join(f"<div><dt>{escape(row['label'])}</dt><dd>{escape(_display(row['value']))}</dd></div>"
                        for row in result['inputs'])
        st.html(f'<dl class="cw-condition-summary">{facts}</dl>')
        return
    if result['kind'] == 'voc':
        from .answer_presentation import voc_material_input_rows

        if quantities := voc_material_input_rows(result):
            st.table(pd.DataFrame(quantities,columns=['항목','기존','신규']).set_index('항목'))
            return
    rows = result['inputs']
    page_size, row_height = 6, 28
    first = 0
    if len(rows) > page_size:
        note, selector = st.columns([3, 1], gap='small', vertical_alignment='center')
        note.caption(f'입력값 {len(rows)}개 · 사용값과 출처는 구분·근거 열에서 확인')
        first = selector.selectbox('표에서 볼 입력값 범위', range(0, len(rows), page_size),
                                   format_func=lambda i: f'{i + 1}–{min(i + page_size, len(rows))}행',
                                   label_visibility='collapsed', key=f'cw_conditions_page_{result["seal"]}')
    page = rows[first:first + page_size]
    table = pd.DataFrame(page, columns=['label', 'value', 'unit', 'basis', 'source']).rename(
        columns=dict(label='항목', value='값', unit='단위', basis='구분', source='근거'))
    table['값'] = table['값'].map(lambda value: _display(value).replace('~','–'))
    st.dataframe(table, hide_index=True, width='stretch', row_height=row_height,
                 height=(len(page) + 1) * row_height + 3)


def _conditions(state):
    with st.container(key='cw_conditions'):
        _conditions_content(state)


def _conditions_content(state, *, embedded=False):
    from clicomap.assistant.local_evidence_question import review_result

    if reviewed := review_result(state):
        from .local_evidence_result import review as source_review

        source_review(reviewed,state['source_review']['revision'])
        return
    result = state.get('result')
    if not embedded:
        st.subheader('이번 결과의 조건·출처' if result and result['kind'] in
                     ('incinerator_reference','road_cleaning_study','forecast_review') else '이번 계산의 조건·출처')
    if result:
        if not embedded:
            st.caption(result['title'])
        if result['kind']=='regional_iam' and result['document'].get('context',{}).get('mode')=='public_case':
            _condition_summary(result)
    if result and result['kind']=='forecast_review':
        from .forecast_review_answer import basis
        basis(result,height=280)
        return
    if result:
        observations = result['kind'] in ('road_cleaning_study','road_observation','road_hourly_case','incinerator_reference')
        inputs, sources_panel, limits, versions = st.tabs(['입력값', '출처', '해석 범위', '자료 버전'],
                                                         default='출처' if observations else '입력값')
        with inputs:
            _condition_input_table(result)
        with limits:
            st.markdown('\n'.join('- '+note.replace('~','–') for note in result['limitations']))
        doc=result['document']
        sources=(doc['evidence']['sources']+doc['evidence']['reused_sources']) if result['kind']=='regional_iam' else doc.get('source_snapshot',{}).get('sources',doc.get('source_snapshot',{}).get('catalog',{}).get('sources',[]))
        if isinstance(sources,dict):
            sources = list(sources.values())
        source_labels = {
            'jeong2026': 'Jeong 외(2026) · 국내 배출 저감과 PM2.5 대기모형 연구',
            'oak2025': 'Oak 외(2025) · 참고 연구',
            'benmap': '미국 EPA BenMAP · 건강영향·경제성 산정 방법',
            'jeong2026_figure6': '권역별 PM2.5 변화 · Jeong 외(2026) 그림 6',
        }
        with sources_panel:
            if result['kind']=='road_cleaning_study':
                from clicomap.reporting.road_cleaning_study import PAIRS

                st.caption(f"공개 조사 35구간 중 현재 조회 조건에 해당하는 {len(result['tables'][PAIRS])}구간입니다.")
            if sources or result['kind']=='comparison':
                if result['kind']=='comparison':st.link_button('CAPSS 공식 배출 통계 안내','https://www.air.go.kr/capss/emission/year.do?menuId=29')
                joint=doc.get('versions',{}).get('integrated_inventory',{})
                if isinstance(joint,dict) and isinstance(joint.get('source_url'),str) and urlsplit(joint['source_url']).scheme in ('http','https'):
                    st.link_button('사용한 2023년 공식 상세 배출자료',joint['source_url'])
                for source in sources:
                    if isinstance(source,dict) and isinstance(source.get('url'),str) and urlsplit(source['url']).scheme in ('http','https'):
                        source_id = source.get('id', '출처 자료')
                        st.link_button(source.get('title', source_labels.get(source_id, source_id))[:140], source['url'])
            else:st.caption('이 결과의 자료 출처는 입력값의 근거 열에서 확인할 수 있습니다.')
        with versions,st.container(height=205,border=False):
            st.write(doc.get('method',doc.get('model',doc.get('model_version',''))))
            st.json(doc.get('data_versions',doc.get('versions',{})),expanded=False)
    elif state.get('fields'):
        st.info('조건을 정리하고 있습니다. 계산이 성립하면 결과와 근거가 여기에 함께 나타납니다.')
        from clicomap.assistant.conversation_parse import LABELS
        pending=set((state.get('pending_recheck') or {}).get('keys',[]))
        st.dataframe([dict(항목=LABELS.get(k,k),값='재확인 중 · 계산에 사용 보류' if k in pending else _display(v)) for k,v in state['fields'].items() if k not in ('illustrative','reference_period')],hide_index=True)
    else:st.info('먼저 검토할 정책을 대화창에 적어주세요.')
    if result and result['kind'] in ('comparison', 'portfolio', 'requirements', 'calendar', 'capacity'):
        with st.container(horizontal=True, key='cw_condition_actions'):
            st.button('예산 변경하기', key='cw_edit_budget', on_click=_queue,
                      args=('예산을 바꾸고 싶어요',), type='tertiary')
            if result['kind'] != 'capacity':
                st.button('기간 변경하기', key='cw_edit_period', on_click=_queue,
                          args=('평가기간을 바꾸고 싶어요',), type='tertiary')


def _visual_result(state, archived, resources, review, show_chart, *, dashboard):
    from .result_overview import result_header

    result = state['result']
    kind, seal = result['kind'], result['seal']
    opened = st.session_state.get('cw_result_drawer') == seal
    subtitle = None
    title = result['title']
    if kind == 'voc':
        region_code = analysis_sectors.result_region(state)
        region = next((row['name'] for row in resources['regions'] if str(row['code']) == region_code), '')
        segments = result['document']['request']['segments']
        basis = ('공개 참고값을 적용한 계산' if any(row.get('evidence') == '대용값' for row in segments)
                 else '입력 조건을 적용한 계산')
        subtitle = ' · '.join(part for part in (region,basis) if part)
    elif kind == 'capacity':
        region = result['document']['request']['region_name']
        if region not in title:
            title = region+' · '+title
    elif kind == 'pathway':
        subtitle = result['document']['request']['region_name']
    elif kind == 'regional_iam':
        subtitle = '공개 공동 정책 모의 · 65세 이상 건강편익의 조건부 추정'

    def open_detail(tab):
        st.session_state.pop('cw_calculation_panel',None)
        select_panel('cw_result_drawer', seal)
        st.session_state['cw_result_detail_tab'] = tab

    def actions():
        with st.container(key='cw_result_tools', horizontal=True, vertical_alignment='center', width='content'):
            st.button('계산 과정', key='cw_visual_calculation', on_click=open_detail, args=('계산 과정',))
            st.button('상세 보기', key='cw_result_details', on_click=open_detail, args=('결과 표',))
            edit = '이 기록으로 새 검토' if st.session_state.get('cw_open_analysis_id') else '조건 바꾸기'
            st.button(edit, key='cw_to_chat', type='tertiary', on_click=focus_composer)

    def overview():
        if kind == 'voc':
            show_chart(result, review, followup=voc_followup_results(state))
        else:
            show_chart(result, review)

    with st.container(key='cw_visual_result'):
        result_header(title, actions, subtitle=subtitle)
        if dashboard:
            from .result_concentration import render as render_result_concentration

            render_result_concentration(result, overview=overview)
        else:
            overview()
        if not opened:
            guide_step('result','결과 읽기','그래프를 확인한 뒤 ‘계산 과정’에서 대입한 값을 확인하세요.')
    if not opened:
        return
    with docked('상세 결과', 'cw_result_drawer'), st.container(key='cw_result_detail_content'):
        with st.container(key='cw_result_tab_strip'):
            tab = st.radio('상세 결과 항목', ('결과 표','조건·출처','계산 과정','저장'),
                           horizontal=True, label_visibility='collapsed', key='cw_result_detail_tab')
        if tab=='결과 표':
            if kind=='voc':
                from .compact_domain_result import render_voc_details

                render_voc_details(result)
            elif kind=='road_cleaning_study':
                from .road_cleaning_study_result import render_details

                render_details(result)
            elif kind=='capacity':
                from .compact_review_board import capacity

                capacity(review,details_only=True)
            elif kind=='pathway':
                from .policy_pathway_workspace import render_result

                render_result(result)
            elif kind=='regional_iam':
                from .compact_regional_iam import render_result

                render_result(result,details_only=True)
            else:
                from .adaptive_result_board import render as render_portfolio

                render_portfolio(review,compact=True,details_only=True,open_policy=_queue)
        elif tab=='조건·출처':
            if pair:=voc_followup_results(state):
                render_voc_followup_conditions(*pair)
            _conditions_content(state,embedded=True)
        elif tab=='계산 과정':
            if kind=='road_cleaning_study':
                from .road_cleaning_study_result import render_aggregation

                render_aggregation(result,embedded=True)
            else:
                from .model_implementation import render_result_panel

                render_result_panel(state,resources['regions'],archived=bool(archived),embedded=True)
        else:
            _downloads(result,review=review,inline=True)


def _current_result(state, archived, *, split, resources, resume_period=False):
    result=state.get('result')
    if not result:
        st.info('아직 이 질문의 계산 결과가 없습니다. 대화에서 필요한 조건을 정리해 주세요.')
        return
    kind = result['kind']
    if kind == 'policy_effect_validation':
        from .policy_effect_validation import render as render_policy_validation

        render_policy_validation(result)
        return True
    focused_voc = kind=='voc' and result['document']['request']['mode']=='material_scenario'
    has_voc_delta = focused_voc and result['document']['result']['conditional_air_voc_change_kg'] is not None
    compact_forecast = kind=='forecast_review' and result['document'].get('version') not in (
        'question_forecast_review_v3','question_forecast_review_v4')
    compact = focused_voc or compact_forecast or kind in ('road_cleaning_study','incinerator_reference')
    inline_actions = compact or kind == 'capacity'
    calculation_open = st.session_state.get('cw_calculation_panel') == result['seal']
    dashboard = split
    split = split and kind!='calendar_count' and not compact
    reviews=archived['reviews'] if archived else st.session_state.get('cw_reviews',{})
    revision=str(result_revision(state))
    review=reviews.get(revision)
    if result['kind'] in ('comparison','portfolio','requirements','calendar','capacity') and review is None:
        from clicomap.assistant.interpretation import NumericEvidenceMismatch

        try:
            review = _capture_review(result,state)
        except NumericEvidenceMismatch:
            st.warning('이 계산 기록의 입력값을 다시 확인해 주세요.')
            st.button('대화에서 입력 확인',key='cw_review_evidence_retry',on_click=analysis_sectors.open_view,args=('대화',))
            return
        if not archived:st.session_state.setdefault('cw_reviews',{})[revision]=review
    from .result_overview import for_result

    show_chart = for_result(result)
    if (show_chart and not resume_period and not st.session_state.get('cw_compare_return')
            and not state.get('clarification') and state.get('purpose_kind')!='next'):
        validate_result(result)
        _visual_result(state,archived,resources,review,show_chart,dashboard=dashboard)
        return dashboard
    from clicomap.assistant.integrated_policy_tradeoff_question import scope_for
    from clicomap.reporting.emission_review import scope_for as emission_scope_for

    replay=state.get('forecast_context') or {}
    intake=state.get('extraction') or {}
    report_panel = None
    def result_actions():
        calculation_label = ('계산 과정 닫기' if calculation_open else
                             '평균 산출 방법' if kind=='road_cleaning_study' else
                             '이 값의 계산' if has_voc_delta else '계산 과정 열기')
        if not calculation_open:
            if not guide_followup_complete(state):
                guide_step('result','추가 질문하기','아래의 ‘조건 바꾸기’를 누르면 이 대화에서 바꿀 값만 이어서 물어볼 수 있어요.')
            elif kind=='incinerator_reference':
                guide_step('result','결과 읽기','수치를 읽고 결산·공표 출처를 확인하세요.',complete=True)
            else:
                guide_step('result','결과 읽기',f'결과를 살펴보고 아래의 ‘{calculation_label}’에서 산정 근거를 확인하세요.')
        with st.container(key='cw_result_tools',horizontal=True,vertical_alignment='center',width='content'):
            if kind != 'incinerator_reference':
                st.button(calculation_label, key='cw_open_calculation',
                          icon=None if kind=='road_cleaning_study' else ':material/chevron_right:',
                          on_click=select_panel, args=('cw_calculation_panel',None if calculation_open else result['seal']))
            st.button('결산·공표 출처' if kind=='incinerator_reference' else '조건·출처',
                      key='cw_to_conditions',on_click=analysis_sectors.open_view,args=('조건·근거',))
            edit_label = '기간 입력으로 돌아가기' if resume_period else (
                '이 기록으로 새 검토' if st.session_state.get('cw_open_analysis_id') else '조건 바꾸기')
            st.button(edit_label,
                      key='cw_to_chat',type='tertiary',on_click=focus_composer)
            if split and not calculation_open:
                st.button('결과 넓게 보기',key='cw_sector_open_result',type='tertiary',
                          on_click=analysis_sectors.open_view,args=('결과 상세',))

    with st.container(key='cw_result_body'):
        if st.session_state.get('cw_open_analysis_id'):
            st.caption(f"저장된 계산 #{revision}")
        if st.session_state.get('cw_compare_return'):
            st.button('선택한 기록 비교로 돌아가기',key='cw_back_to_record_compare',
                      on_click=analysis_sectors.open_view,args=('기록 비교',))
        if not inline_actions:
            result_actions()
        if split and not calculation_open:
            with st.container(key='cw_analysis_split'):
                primary,side=st.columns([3,1],gap='small')
                with side,st.container(key='cw_result_side'):
                    related = st.container()
                    report_panel = st.container()
        elif split:
            primary=st.container()
            with st.container(key='cw_result_secondary',horizontal=True):
                related=st.container()
                report_panel=st.container()
        else:
            primary=st.container()
        with primary,st.container(key='cw_primary_sector'):
            if applied := budget_period_caption(result):
                record = '' if archived else f'계산 기록 #{revision} · '
                st.caption(record+applied)
            if (result.get('adapter_request',{}).get('question') or '').startswith(PRACTICE_QUESTION):
                st.caption('연습 예시 · 가정한 입력값으로 계산')
            if pair:=voc_followup_results(state):
                render_voc_followup_conditions(*pair)
            _result(result,review,resume_policy=bool(state.get('forecast_policy')),tradeoff=scope_for(result,state),
                    replay_focus=replay.get('replay_diagnostics'),replay_comparison=replay.get('replay_comparison'),
                    replay_choice=replay.get('replay_choice'),replay_clock=replay.get('replay_clock'),report_panel=report_panel,
                    clarification=(state.get('clarification') or {}).get('prompt'),
                    case_change_notice=intake.get('case_restore_notice') or intake.get('case_removal_notice'),
                    emission_scope=emission_scope_for(state,result),result_actions=result_actions if inline_actions else None)
            manure = result['kind']=='annual_activity' and 'manure' in result['document']
            if not archived and result['kind'] in ('emergency_response','lez_window','freight_electrification','school_bus_transition','bus_lifecycle','delivery_moto','sweeper_transition','forklift_priority','excavator_upgrade','quarry_transport','pump_replacement','coal_transfer','parking_demand','commute_cycling','bus_priority','tourist_shuttle','home_retrofit','kerosene_heatpump','boiler_rollout','wood_heating','gas_connection','classroom_ventilation','building_hvac','seasonal_heating','community_air','school_exposure','printing_voc','carbon_replacement') and state.get('clarification'):
                st.caption(state['clarification']['prompt'])
                _clarification_choices(state)
            if not archived and (manure or result['kind'] in ('industrial_waste_heat','waste_heat','waste_diversion','maintenance_review','furnace_trial','industrial_capture','vapor_recovery','shore_load','shore_berth','shore_priority','port_budget','cargo_equipment','shipyard_dust','stockpile_control','port_truck_queue','port_ice_load','wheelwash','construction_dust','earthwork_support','playground_exposure','recycled_aggregate','sweeping_service','sweeping_trial','road_link_review','flood_cleanup','corridor_restriction','carfree','school_idling','coal_emissions','backup_power','rice_ammonia','shore_cost_boundary','shore_utilization','road_distance_range','voc_sensitivity','stack_coverage','facility_ranking','burner_priority','traffic_compliance','capss_basis','regional_traffic','industrial_city')) and state.get('clarification'):
                st.caption(state['clarification']['prompt'])
                _clarification_choices(state)
        if split:
            with related:
                if not archived and result['kind'] in ('emergency_response','lez_window','freight_electrification','school_bus_transition','bus_lifecycle','delivery_moto','sweeper_transition','forklift_priority','excavator_upgrade','quarry_transport','pump_replacement','coal_transfer','parking_demand','commute_cycling','bus_priority','tourist_shuttle','home_retrofit','kerosene_heatpump','boiler_rollout','wood_heating','gas_connection','classroom_ventilation','building_hvac','seasonal_heating','community_air','school_exposure','printing_voc','carbon_replacement') and state.get('clarification'):
                    from .structured_retry import render as render_pending_inputs

                    render_pending_inputs(state,resources['regions'],lambda question:_send(question,resources,None,False),
                                            outstanding_only=True,show_prompt=False)
                load = result['kind']=='industry_provenance' and result['document'].get('mode')=='industrial_load'
                if not archived and state.get('clarification') and (load or result['kind'] in ('annual_activity','exhaust_balance','coal_emissions','backup_power','rice_ammonia','shore_berth','shore_priority','port_budget','cargo_equipment','shipyard_dust','stockpile_control','port_truck_queue','port_ice_load','wheelwash','construction_dust','earthwork_support','playground_exposure','recycled_aggregate','sweeping_service','sweeping_trial','road_link_review','flood_cleanup','corridor_restriction','carfree','school_idling','shore_cost_boundary','shore_utilization','road_distance_range','voc_sensitivity','stack_coverage','facility_ranking','burner_priority','traffic_compliance','capss_basis','regional_traffic','industrial_city') or result['document'].get('evaluation') in ('share_range','emission_threshold')):
                    from .structured_retry import render as render_structured

                    render_structured(state,resources['regions'],lambda question:_send(question,resources,None,False),
                                      outstanding_only=True,show_prompt=not (load or manure or result['kind'] in ('exhaust_balance','coal_emissions','backup_power','rice_ammonia','shore_berth','shore_priority','port_budget','cargo_equipment','shipyard_dust','stockpile_control','port_truck_queue','port_ice_load','wheelwash','construction_dust','earthwork_support','playground_exposure','recycled_aggregate','sweeping_service','sweeping_trial','road_link_review','flood_cleanup','corridor_restriction','carfree','school_idling','shore_cost_boundary','shore_utilization','road_distance_range','voc_sensitivity','stack_coverage','facility_ranking','burner_priority','traffic_compliance','capss_basis','regional_traffic','industrial_city')))
                analysis_sectors.render_validation_link()
                if not archived and state.get('purpose_kind')=='next':
                    st.caption('다음 검토')
                    remaining = state.get('purpose_remaining',[])
                    if remaining and not remaining[0]['value']:
                        st.caption(state['clarification']['prompt'])
                    _clarification_choices(state)


def _render_calculation_panel(state, regions, archived):
    result = state.get('result')
    if not result or st.session_state.get('cw_calculation_panel') != result['seal']:
        return
    if result['kind']=='road_cleaning_study':
        from .road_cleaning_study_result import render_aggregation

        render_aggregation(result)
    else:
        from .model_implementation import render_result_panel

        render_result_panel(state,regions,archived=bool(archived))


def render():
    inject()
    st.session_state.setdefault('cw_state',new_state())
    _history_ready()
    if st.session_state.get('cw_expert'):
        header.brand(tagline=False)
        if st.button('대화 작업실로 돌아가기',key='cw_back'):
            st.session_state['cw_expert']=False;st.rerun()
        from .policy_assistant import render as legacy,_accept_question
        if st.session_state.pop('cw_expert_prepare',False):
            resources,_=_resources()
            _accept_question(st.session_state['cw_state'].get('question',''),resources['regions'],False,context_mode='new')
            st.session_state['assistant_workflow']='기존 정책 분석'
        legacy();return
    with st.container(key='cw_shell'):
        with st.container(key='cw_workbench'):
            identity,navigation,actions=st.columns([2,5,1.2],vertical_alignment='center',gap='small')
            with identity:header.brand(tagline=False)
            with actions,st.container(key='cw_toolbar',horizontal=True,horizontal_alignment='right'):
                with st.popover('메뉴',key='cw_history_menu',on_change='rerun'):
                    st.button('새 대화',key='cw_new',width='stretch',on_click=_reset_chat)
                    _history_menu()
                    config,use_ai=_settings()
        if st.session_state.get('cw_history_error'):st.caption(st.session_state['cw_history_error'])
        resources,errors=_resources()
        for err in errors:st.caption(err)
        pending=st.session_state.pop('cw_pending',None)
        public=st.session_state.pop('cw_pending_public',False)
        if pending:_send(pending,resources,config,use_ai and not public and pending!=PRACTICE_QUESTION)
        transition=st.session_state.pop('cw_next_view',None)
        if transition:st.session_state['cw_view']=transition
        initial_view={'outlook':'내일 농도','model':'모형 구현',
                      'policy-map':analysis_sectors.CONCENTRATION_MAP_VIEW}.get(st.query_params.get('view'),'대화')
        initial_implementation=initial_view=='모형 구현' and 'cw_view' not in st.session_state
        st.session_state.setdefault('cw_view',initial_view)
        if st.session_state['cw_view']=='AI·계산 검증':st.session_state['cw_view']='모형 검증'
        archived=st.session_state.get('cw_open_analysis')
        state=archived['state'] if archived else st.session_state['cw_state']
        view=st.session_state['cw_view']
        if view != '대화':
            st.html('<span class="cw-reading-view" hidden></span>')
        resume_period = False
        if not archived and view in ('결과','결과 상세','조건·근거','모형 구현'):
            from clicomap.assistant.grounded_reply import budget_period_recheck, saved_result_projection

            if saved := saved_result_projection(state):
                resume_period = budget_period_recheck(state)
                state=saved
                archived={'state':saved,'reviews':st.session_state.get('cw_reviews',{})}
                if view in ('결과','결과 상세','조건·근거'):
                    st.caption(f"직전 확정 계산 기록 #{saved['result_revision']} · 보류 중인 변경은 대화에서 이어갈 수 있어요.")
        with navigation:analysis_sectors.navigation(view,bool(state.get('result')),_browse_resources)
        if view in ('결과','결과 상세'):
            with st.container(key='cw_result_dashboard'):
                rendered_dashboard = _current_result(state,archived,split=view=='결과',
                                                     resources=resources,resume_period=resume_period)
                if view=='결과' and state.get('result') and not rendered_dashboard:
                    from .result_concentration import render as render_result_concentration

                    render_result_concentration(state['result'])
        elif view=='조건·근거':_conditions(state)
        elif view=='기록 비교':
            from .analysis_record_compare import render as compare_records
            compare_records(st.session_state['cw_history_store'],st.session_state['cw_history_owner'],
                            partial(_open_history,from_compare=True),
                            request=st.session_state['cw_state'].get('history_compare'),
                            preferred=st.session_state.get('cw_open_analysis_id'))
        elif view=='대기·건강':
            from .regional_iam import render as render_iam
            render_iam(state,compact=True)
        elif view==analysis_sectors.CONCENTRATION_MAP_VIEW:
            from .policy_concentration_map import render as render_concentration_map

            render_concentration_map()
        elif view=='내일 농도':
            from .next_day_pm import render as render_outlook
            render_outlook(resources['regions'],analysis_sectors.result_region(state))
        elif view in ('모형 구현','회의용 한 장'):
            if proof:=st.session_state.get('cw_record_audit_proof'):
                from .analysis_record_compare import render_proof

                render_proof(st.session_state['cw_history_store'],st.session_state['cw_history_owner'],proof)
            else:
                from .model_implementation import render as render_implementation

                render_implementation(state, resources['regions'], archived=bool(archived), briefing=view=='회의용 한 장')
        elif view=='모형 검증':
            current=bool(st.session_state.get('cw_assurance_focus'))
            if current and (state.get('result') or {}).get('kind')=='road_hourly_case':
                from .road_hourly_result import render_validation

                render_validation(state['result'])
            elif current and (state.get('result') or {}).get('kind')=='exhaust_balance':
                from .exhaust_balance_result import render_validation as render_exhaust_validation

                render_exhaust_validation(state['result'])
            else:
                from .ai_model_assurance import render as render_assurance

                render_assurance(state, resources['regions'], current=current)
        else:
            _chat(state,resources['regions'])
            if not archived and state['messages']:
                from .structured_retry import render as render_structured

                render_structured(state,resources['regions'],lambda question:_send(question,resources,None,False))
            if state.get('route')=='pathway' and not archived:
                from .policy_pathway_workspace import render_inputs
                def accept_pathway(request):
                    from clicomap.assistant.pathway_conversation import calculate
                    context=_policy_context(request['region'])
                    updated=calculate(st.session_state['cw_state'],request,context)
                    st.session_state['cw_state']=updated
                    st.session_state['cw_transcript'].extend(deepcopy(updated['messages'][-2:]))
                    _save_history();st.session_state['cw_next_view']='결과';st.rerun()
                with st.expander('기간별 실행계획 열기'):
                    render_inputs(state,resources,accept_pathway)
        if view in ('결과','결과 상세','조건·근거'):
            _render_calculation_panel(state,resources['regions'],archived)
        if not state['messages'] and not archived and view=='대화':
            with st.container(key='cw_start'):
                _welcome()
        if state.get('history') and view=='조건·근거':
            with st.expander('이전 계산 기록'):
                selected=st.selectbox('이전 계산 선택',range(len(state['history'])),format_func=lambda i:f"계산 {state['history'][i]['revision']} · {state['history'][i]['result']['title']}",key='cw_history_select')
                old=state['history'][selected]['result']
                st.caption('이전 입력으로 계산한 기록입니다. 현재 질문의 결과와 구분합니다.')
                old_revision=state['history'][selected]['revision']
                st.write(old['summary']);_downloads(old,'cw_past_'+str(old_revision),st.session_state.get('cw_reviews',{}).get(str(old_revision)))
        if view=='대화':_interpretation(state)
        footnote='계획표에서 확인한 실행 조건으로 월별 비용·효과를 계산합니다.' if state.get('route')=='pathway' else '결과를 본 뒤에도 기간·예산·비교할 정책을 이어서 바꿀 수 있습니다.'
        if (result := state.get('result')) and is_voc_material_result(result):
            footnote='용제 사용량이나 함유량 등 바꿀 조건만 이어서 물어보세요.'
        if state.get('route')=='road_hourly_case':footnote='대화에서 비교할 측정소·시각·물질을 바꿀 수 있습니다.'
        if state.get('route')=='coating_oxidizer':footnote='대화에서 도입 개월 수, 생산량, 가스 사용량을 바꿔 다시 비교할 수 있습니다.'
        if state.get('route')=='solvent_balance':footnote='대화에서 기존·대안의 연간 투입이나 폐용제 반출 조건을 수정할 수 있습니다.'
        if state.get('route')=='cooking_program':footnote='대화에서 지원 예산, 점주 비용, 평일·주말 조리시간을 바꿔 비교할 수 있습니다.'
        if state.get('route')=='market_electrification':footnote='대화에서 개장일, 인입 견적, 임차료나 배출 조건을 바꿀 수 있습니다.'
        if state.get('route')=='asset_lifecycle':footnote='대화에서 장비 수명, 교체비 또는 마지막 해의 회수액을 바꿔 비교할 수 있습니다.'
        if state.get('route')=='cross_endpoint':footnote='대화에서 비교 기간, 비용 부담 범위 또는 확인할 성과 지표를 바꿀 수 있습니다.'
        if state.get('route')=='joint_targets':footnote='대화에서 예산, 최소 감축 목표, 필수 후보와 사업장 수를 바꿀 수 있습니다.'
        if state.get('route')=='shared_stack':footnote='대화에서 공통 대상 비중, 감축률, 적용 순서와 가동 방식을 바꿀 수 있습니다.'
        if state.get('route')=='shared_power':footnote='대화에서 시간대별 최대 부하, 접속 수, 예산과 전력량 단가를 바꿀 수 있습니다.'
        if state.get('route')=='firm_allocation':footnote='대화에서 업체별 상한, 소규모 배분율, 가동 기간과 감축 목표를 바꿀 수 있습니다.'
        if state.get('route')=='annual_budget':footnote='대화에서 두 비용 한도, 가동 지연, 첫해 감축 목표를 바꿀 수 있습니다.'
        if state.get('route')=='boundary_traffic':footnote='대화에서 방향별 우회율, 단속 중단 일수와 지역별 지출을 바꿀 수 있습니다.'
        if state.get('route')=='shared_asset':footnote='대화에서 도시별 분담률, 청소 작업과 차고지의 공차 이동 거리를 바꿀 수 있습니다.'
        if state.get('route')=='neighbor_pm':footnote='대화에서 비교 기간, 측정소 그룹과 제외할 바람 방향을 바꿀 수 있습니다.'
        if state.get('route')=='forecast_availability':footnote='대화에서 예보 대상일 또는 발표·입수 시각을 날짜와 함께 바꿀 수 있습니다.'
        if state.get('route')=='industry_provenance':footnote='대화에서 가동시간을 바꾸거나 실제 배출 자료와 공개 참고값을 확인할 수 있습니다.'
        if state.get('route')=='exhaust_balance':
            footnote=('대화에서 비교할 물질과 두 계절을 바꿀 수 있습니다.' if state['fields'].get('mode')=='published'
                      else '대화에서 순농도·환기량·가동시간의 기준 대비 비율을 바꿀 수 있습니다.')
        if view=='대기·건강':footnote='공개 연간 사례와 조건부 건강 계산 · 신규 정책에 적용하려면 일치하는 대기모형 근거가 필요합니다.'
        if state.get('route')=='forecast':footnote='보유 날짜의 전망과 관측을 대조합니다. 정책의 예산·시행 조건은 별도로 보존합니다.'
        if state['messages'] and view=='대화':
            st.markdown('<div class="cw-footnote">'+footnote+'</div>',unsafe_allow_html=True)
        if initial_implementation or transition in ('결과','결과 상세','조건·근거','대기·건강','내일 농도','모형 검증','모형 구현','기록 비교'):
            revision=state.get('revision',0)
            revision=revision if type(revision) is int else 0
            # Re-entering the same calculation also needs a fresh focus event;
            # its result revision may be unchanged after a display selection.
            generation=st.session_state.get('cw_focus_generation',0)
            generation=generation if type(generation) is int else 0
            st.session_state['cw_focus_generation']=generation+1
            marker=f'// cw revision {revision}, focus {generation+1}, {view}\n'
            st.html(RESULT_FOCUS_SCRIPT.replace('requestAnimationFrame(',marker+'requestAnimationFrame(',1),unsafe_allow_javascript=True)
    # Keep one composer registered across views. CSS pins it without using
    # Streamlit's bottom root, which can scroll the page on result changes.
    placeholder='바꿀 조건이나 더 알고 싶은 내용을 적어주세요.' if state['messages'] else '정책에 대해 질문해 주세요.'
    if view=='대화':
        from clicomap.assistant.grounded_reply import budget_period_recheck

        if budget_period_recheck(state):
            placeholder='확정한 평가 기간을 적어주세요.'
    result_question = ((state.get('result') or {}).get('adapter_request') or {}).get('question') or ''
    if view=='대화' and result_question==PRACTICE_QUESTION:
        placeholder='예: '+PRACTICE_FOLLOWUP
    with st.container(key='cw_composer'):
        if view=='대화' and st.session_state.get('cw_guide_active'):
            if st.session_state.get('cw_example_draft'):
                guide_step('composer','추가 질문 보내기' if state['messages'] else '질문 보내기',
                           '아래 예시를 읽고 보내기 화살표를 누르세요. 원하는 값으로 바꿔도 돼요.')
            elif not state['messages']:
                guide_step('composer','첫 질문 쓰기','아래에 지역, 사업, 알고 싶은 결과를 적고 보내기 화살표를 누르세요.')
            elif state.get('clarification') and not state['clarification'].get('choices'):
                guide_step('composer','조건 이어서 적기','답변에서 확인을 요청한 정보를 아래에 적어 보내세요.')
        elif view in ('대화','결과','결과 상세') and st.session_state.get('cw_example_draft'):
            st.html('<p class="cw-draft-hint" role="status">질문을 채웠어요. 내용을 확인하고 입력창의 전송 버튼을 눌러 주세요.</p>')
        with st.container(key='cw_composer_row',horizontal=True,wrap=False,vertical_alignment='center',gap=None):
            if view=='대화':
                from .report_attachment import render as render_report_attachment

                render_report_attachment(
                    lambda question, name, check_ai: _send(
                        question, resources, config if check_ai else None, check_ai, report_name=name,
                    ),
                    ai_available=use_ai,
                )
            st.chat_input(placeholder,key='cw_message',max_chars=4000, disabled=view=='모형 구현',
                          on_submit=_capture_submission, submit_mode='disable')
        if view == '대화' and st.session_state.pop('cw_focus_composer', False):
            generation = st.session_state.get('cw_composer_focus_generation', 0) + 1
            st.session_state['cw_composer_focus_generation'] = generation
            st.html(COMPOSER_FOCUS_SCRIPT.replace('requestAnimationFrame(',
                    f'// focus {generation}\nrequestAnimationFrame(',1),unsafe_allow_javascript=True)

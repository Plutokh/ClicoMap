"""Everyday policy UX: a short conversation opens a reproducible result workspace."""
from datetime import datetime
from copy import deepcopy
from html import escape
from zoneinfo import ZoneInfo
from urllib.parse import urlsplit
import math
import sqlite3

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from clicomap.assistant.conversation_state import result_revision
from clicomap.assistant.conversation import CAPABILITIES,new_state,respond,exports
from clicomap.assistant.conversation_models import validate_result
from . import planning_data as data
from .conversation_style import inject
from .theme import palette,style_fig
from .conversation_history import HistoryStore,browser_profile,new_id,copy_history
from .policy_workbench import FOLLOWUPS,render_context,render_examples,render_followups,render_trace
from . import analysis_sectors

NOTICE_BUDGET_VIEW_CACHE='cw_notice_budget_view'

# Trusted, static UI code only. No question, model output or connection setting
# is interpolated here. A new result must be visible and announced to keyboard
# and screen-reader users instead of leaving focus in the old bottom composer.
RESULT_FOCUS_SCRIPT='''<script>
requestAnimationFrame(() => {
  const input = document.activeElement;
  if (input?.getAttribute('data-testid') === 'stChatInputTextArea') input.blur();
  const title = document.querySelector('.cw-board-title, .cw-answer h2, .st-key-cw_shell h3');
  if (title) { title.setAttribute('tabindex', '-1'); title.focus({preventScroll: true}); }
  for (const main of document.querySelectorAll('[data-testid="stAppScrollToBottomContainer"], [data-testid="stMain"]')) {
    main.scrollTo({top: 0, behavior: 'auto'});
  }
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
    from clicomap.data_access.inventory_fuel_proxy import load_inventory_fuel_proxy
    try:resources['inventory_fuel_proxy']=load_inventory_fuel_proxy()
    except (OSError,ValueError,KeyError):errors.append('선택형 공동 물질 대용 시나리오의 검수 자료를 준비하지 못했습니다.')
    return resources,errors


def _queue(text):
    st.session_state['cw_pending']=text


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
    if st.session_state.get('cw_open_analysis'):return
    state=st.session_state['cw_state']
    if not st.session_state.get('cw_transcript'):return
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
    st.session_state.update(cw_state=new_state(),cw_thread_id=new_id(),cw_transcript=[],cw_next_view='대화')
    for key in ('cw_pending','cw_reviews','cw_open_analysis','cw_history_saved','cw_history_select',NOTICE_BUDGET_VIEW_CACHE):
        st.session_state.pop(key,None)


def _open_history(record_id,analysis=False):
    _save_history()
    try:
        saved=st.session_state['cw_history_store'].load(st.session_state['cw_history_owner'],record_id,analysis=analysis)
    except (OSError,sqlite3.Error,ValueError,KeyError,TypeError):
        st.session_state['cw_history_error']='이 기록을 열지 못했습니다. 현재 대화는 유지했습니다.';return
    st.session_state.pop('cw_pending',None)
    st.session_state.pop('cw_history_select',None)
    st.session_state.pop(NOTICE_BUDGET_VIEW_CACHE,None)
    if analysis:
        st.session_state['cw_open_analysis']=saved
        st.session_state['cw_next_view']='결과'
    else:
        st.session_state.update(cw_state=saved['state'],cw_reviews=saved['reviews'],cw_transcript=saved['transcript'],
            cw_thread_id=record_id,cw_next_view='대화')
        st.session_state.pop('cw_open_analysis',None)


def _history_page(page=0):
    st.session_state['cw_history_page']=max(0,page)
    for key in ('cw_thread_choice','cw_analysis_choice'):st.session_state.pop(key,None)


def _history_menu():
    with st.popover('기록',icon=':material/history:',width='stretch'):
        st.markdown('**지난 대화와 분석**')
        st.button('저장된 분석 비교',key='cw_compare_history',on_click=analysis_sectors.open_view,args=('기록 비교',),width='stretch')
        st.caption('새 대화를 시작해도 기록은 남습니다. 같은 브라우저와 실행 환경에서 다시 열 수 있습니다.' if st.session_state.get('cw_history_durable') else '현재 탭의 기록입니다. 브라우저 저장이 준비되면 자동으로 보관합니다.')
        query=st.text_input('기록 검색',placeholder='지역이나 질문으로 찾기',key='cw_history_query',on_change=_history_page)
        store=st.session_state['cw_history_store'];owner=st.session_state['cw_history_owner']
        page=st.session_state.get('cw_history_page',0)
        try:threads=store.threads(owner,query,page*100);analyses=store.analyses(owner,query,page*100)
        except (OSError,sqlite3.Error,ValueError,TypeError):
            st.caption('기록 목록을 읽지 못했습니다. 현재 대화는 계속 사용할 수 있습니다.');return
        if threads:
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


def _recent_threads():
    try:threads=st.session_state['cw_history_store'].threads(st.session_state['cw_history_owner'])[:3]
    except (OSError,sqlite3.Error,ValueError):return
    if not threads:return
    with st.popover('이전 검토 이어가기'):
        for thread in threads:
            st.button(thread['title'],key='cw_recent_'+thread['id'],on_click=_open_history,args=(thread['id'],),icon=':material/chat_bubble_outline:',width='stretch')


def _send(text,resources,config,use_ai):
    from clicomap.assistant.analysis_history_question import requested as compare_history

    archived=None if compare_history(text) else st.session_state.pop('cw_open_analysis',None)
    if archived:
        st.session_state.update(cw_state=deepcopy(archived['state']),cw_reviews=deepcopy(archived['reviews']),
            cw_transcript=deepcopy(archived['transcript']),cw_thread_id=new_id())
        if not st.session_state['cw_transcript']:
            st.session_state['cw_transcript']=[dict(role='user',content=archived['state']['question']),dict(role='assistant',content=archived['state']['result']['summary'])]
    def resolve_action_review(doc, choice):
        from .forecast_action_rule_view import _resolve_view

        return _resolve_view(doc, choice)

    with st.spinner('질문과 자료를 확인하고 있습니다…'):
        state=respond(st.session_state.get('cw_state'),text,resources,config=config,use_llm=use_ai,
            today=datetime.now(ZoneInfo('Asia/Seoul')).date().isoformat(),action_review_resolver=resolve_action_review)
    requested_view=state.pop('view_request',None)
    st.session_state['cw_state']=state
    st.session_state['cw_transcript'].extend(deepcopy(state['messages'][-2:]))
    if not requested_view and state.get('result') and state['result']['kind'] in ('comparison','portfolio','requirements','calendar','capacity'):
        reviews=st.session_state.setdefault('cw_reviews',{})
        revision=str(result_revision(state))
        if revision not in reviews:reviews[revision]=_capture_review(state['result'],state.get('extraction'))
        keep={revision,*(str(h['revision']) for h in state['history'])}
        st.session_state['cw_reviews']={k:v for k,v in reviews.items() if k in keep}
    elif not requested_view and state.get('result') and state['result']['kind']=='pathway' and 'observation_context' not in state['result']:
        from clicomap.reporting.policy_pathways import result as pathway_result
        current=state['result'];context=_policy_context(current['document']['request']['region'])
        state['result']=pathway_result(current['document'],current['adapter_request']['question'],
            current.get('comparison_documents'),current.get('comparison_options'),context)
    _save_history()
    st.session_state['cw_next_view']=requested_view or ('결과' if state.get('result') else '대화')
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


def _capture_review(result,extraction=None):
    from clicomap.reporting.municipal_brief import create
    context=_policy_context(result['document']['request']['region'])
    from clicomap.assistant.interpretation import create as create_interpretation
    return create(result,context,create_interpretation(result,extraction))


def _display(value):
    if value is None:return '미산출'
    if type(value) in (int,float):
        if not math.isfinite(value):return '미산출'
        if value==0:return '0'
        return f'{value:,.4g}' if abs(value)<1 else f'{value:,.3f}'.rstrip('0').rstrip('.')
    return str(value)


def _settings():
    from .llm_settings import render as render_settings
    with st.popover('설정',icon=':material/tune:',width='stretch'):
        config=render_settings()
        use_ai=st.toggle('AI로 문장 이해',value=True,disabled=config is None,key='cw_use_ai',
            help='연결 정보가 있으면 AI가 명시한 조건만 정리합니다. 수치는 계산 모델이 산출합니다.')
        st.caption('키 없이도 로컬에서 인식할 수 있는 표현과 공개 기록 조회를 사용할 수 있습니다.')
        st.button('세부 모델·기존 비교 화면 열기',key='cw_open_expert',on_click=_open_specialist,width='stretch')
    st.session_state['assistant_llm_connection']=config
    return config,bool(config is not None and use_ai)


def _welcome():
    st.markdown(
        '<section class="cw-hero" aria-labelledby="cw-start-title">'
        '<div class="cw-kicker">지자체 정책 검토</div>'
        '<h1 id="cw-start-title">어떤 미세먼지 정책을 검토할까요?</h1>'
        '<p>비교할 사업이나 알고 싶은 효과를 적어주세요. 지역·기간·예산은 아는 만큼만 입력해도 됩니다.</p>'
        '</section>', unsafe_allow_html=True)


def _example_sources():
    with st.popover('검토 범위와 예시 출처'):
        scope,sources=st.tabs(['검토 범위','예시 출처'])
        with scope:
            st.caption('공개 단가를 연결한 자동 배분은 경유버스 장치·LNG 보일러를 비교합니다. 기간별 실행계획에서는 산업·항만 등 직접 입력한 후보도 함께 비교할 수 있습니다.')
            _capabilities()
        with sources:
            _example_budgets()


def _example_budgets():
    st.markdown('[강남구 2025년 저소득층 보일러 지원](https://www.gangnam.go.kr/board/B_000031/1074206/view.do?mid=ID01_0313): 확보 예산 3,600만 원, 가구당 지원 60만 원. 교체비 약 90만 원은 별도 총비용 참고치입니다.')
    st.markdown('[서울시 2025년 운행경유차 배출가스 저감 예산](https://mas.smc.seoul.kr/attach/record/SEOUL/appendix/a11/A0069927.pdf?time=20260621093830): 서울시 전체 여러 세부사업을 합친 편성액 323억 9,600만 원, 10월 실적 249억 6,300만 원. 특정 자치구·버스 사업비가 아닙니다.')
    st.markdown('[서울시 2025년 소규모 세탁소 VOC 저감시설](https://mas.smc.seoul.kr/attach/record/SEOUL/appendix/a11/A0069927.pdf?time=20260621093830): 사업비 4억 8,000만 원 편성(시비 80%·자부담 20%). 지원사업 범위와 실제 집행액은 구분해야 합니다.')
    st.caption('예시의 5억 원과 연차별 1·2·3억 원은 사업 확대를 검토하기 위한 가상 공공지원 예산입니다. 실제 배정·집행액이 아닙니다. 고농도 이틀 대응에는 연간 예산을 임의 배분하지 않습니다.')


def _capabilities():
    for c in CAPABILITIES:
        st.markdown('**'+c['label']+'** · '+c['description'])
        st.caption(' / '.join(c['outputs'])+(' · 분야별 조건 화면으로 연결' if c['mode']=='specialist' else ' · 대화에서 조건을 채우면 계산'))


def _chat_feed(state):
    with st.container(height=320,border=False,key='cw_chat_feed',autoscroll=True):
        transcript=st.session_state.get('cw_open_analysis',{}).get('transcript') if st.session_state.get('cw_open_analysis') else st.session_state.get('cw_transcript')
        messages=transcript or state['messages']
        results=[r for r in [state.get('result'),*(h.get('result') for h in reversed(state.get('history',[])))] if r]
        matched_turns={}
        for i in range(len(messages)-1,0,-1):
            message,previous=messages[i],messages[i-1]
            if message['role']!='assistant' or previous['role']!='user':
                continue
            turn=previous['content'].strip()
            for j,result in enumerate(results):
                recorded=result.get('adapter_request',{}).get('question') or ''
                if (recorded==turn or recorded.endswith('\n추가 조건: '+turn)) and message['content'].endswith(result['summary']):
                    matched_turns[i]=results.pop(j)
                    break
        question=''
        for i,m in enumerate(messages):
            with st.chat_message(m['role']):
                role='검토 답변' if m['role']=='assistant' else '질문'
                st.html(f'<div class="cw-message-label">{role}</div>')
                if m['role']=='assistant':
                    from .answer_presentation import render as render_answer
                    render_answer(m['content'],question=question,result=matched_turns.get(i))
                else:
                    question=m['content'];st.markdown(m['content'])


def _chat_actions(state,regions):
    render_context(state,regions)
    clarification=state.get('clarification')
    if clarification:
        st.caption(clarification['reason'])
        with st.container(key='cw_choices'):
            choices=clarification.get('choices',[])
            for i,choice in enumerate(choices):st.button(choice,key=f'cw_choice_{state["revision"]}_{i}',on_click=_queue,args=(choice,),width='stretch')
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
        st.button('계산 결과 보기',key='cw_show_result',on_click=lambda:st.session_state.update(cw_next_view='결과'),width='stretch')


def _chat(state,regions):
    if not state['messages']:return
    with st.container(key='cw_conversation_panes'):
        transcript,review=st.columns([7,3],gap='medium')
        with transcript:_chat_feed(state)
        with review,st.container(key='cw_context_rail',border=True):
            st.markdown('**현재 검토**')
            _chat_actions(state,regions)


def _interpretation(state):
    extraction=state.get('extraction',{})
    if extraction.get('interpreter') in ('compatible_llm','local_fallback'):
        with st.expander('해석된 조건과 원문 보기'):
            from clicomap.assistant.conversation_parse import LABELS
            proposals=extraction.get('proposals',[])
            if proposals:
                labels={'accepted':'원문 대조 통과','ignored':'적용하지 않음','rejected':'대조 불일치'}
                st.dataframe([dict(항목=LABELS.get(p.get('key'),p.get('key') if state.get('route')=='regional_iam' else '지원 범위 밖 항목'),제안값=_display(p.get('value')),
                    근거문구=p.get('quote',''),검토결과=labels.get(p.get('status'),''),이유=p.get('reason','')) for p in proposals],hide_index=True,width='stretch')
            if not extraction.get('ai_updates'):
                st.caption('이번 AI 응답에서 채택한 조건은 없습니다. 현재 확인된 조건은 로컬 문장 해석으로 유지합니다.')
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


def _downloads(result,prefix='cw',review=None,back=False,conditions=False,resume_policy=False,*,verified_bundle=None):
    if verified_bundle is not None:bundle=verified_bundle
    elif review is not None:
        from clicomap.reporting.municipal_brief import exports as brief_exports
        if review['result']!=result:raise ValueError('현재 계산과 종합 검토 기록이 다릅니다.')
        bundle=brief_exports(review)
    else:bundle=_verified_exports(result)
    with st.container(key=prefix+'_exports'):
        cols=st.columns(3+int(back)+int(conditions)+int(back and result['kind'] in FOLLOWUPS))
    cols[0].download_button('보고서 받기',bundle['html'],'policy-review.html','text/html',key=prefix+'_html',icon=':material/download:',width='stretch',on_click='ignore')
    cols[1].download_button('결과 표 저장',bundle['csv'],'policy-results.csv','text/csv',key=prefix+'_csv',width='stretch',on_click='ignore')
    cols[2].download_button('계산 조건 저장',bundle['json'],'policy-calculation.json','application/json',key=prefix+'_json',width='stretch',on_click='ignore')
    if conditions:cols[3].button('사용한 조건·근거 확인',key='cw_to_conditions',on_click=lambda:st.session_state.update(cw_next_view='조건·근거'),width='stretch')
    if back:
        col=cols[3+int(conditions)]
        if resume_policy:
            from clicomap.assistant.forecast_conversation import RESUME
            col.button(RESUME,key='cw_forecast_resume',on_click=_queue,args=(RESUME,),width='stretch')
        else:col.button('조건 바꿔 대화하기',key='cw_to_chat',on_click=lambda:st.session_state.update(cw_next_view='대화'),width='stretch')
        if result['kind'] in FOLLOWUPS:
            with cols[-1]:render_followups(result['kind'])


def _result(result,review=None,*,resume_policy=False,replay_focus=None,replay_comparison=None,replay_choice=None,replay_clock=None,tradeoff=None):
    if result['kind']=='exhaust_balance':
        from .exhaust_balance_result import render as render_exhaust

        render_exhaust(result)
        _downloads(result,back=True,conditions=True)
        return
    if result['kind']=='road_hourly_case':
        from .road_hourly_result import render as render_hourly

        render_hourly(result)
        _downloads(result,back=True,conditions=True)
        return
    if result['kind']=='road_cleaning_study':
        from .road_cleaning_study_result import render as render_cleaning_study

        render_cleaning_study(result)
        _downloads(result,back=True,conditions=True)
        return
    if result['kind']=='road_observation':
        from .road_observation_result import render as render_observation

        render_observation(result)
        _downloads(result,back=True,conditions=True)
        return
    if result['kind']=='road_treatment':
        from .road_treatment_result import render as render_treatment

        render_treatment(result)
        _downloads(result,back=True,conditions=True)
        return
    if result['kind']=='stack_mass':
        validate_result(result)
        st.subheader(result['title'])
        st.caption(result['summary'])
        for col, metric in zip(st.columns(3), result['metrics']):
            col.metric(metric['label'], f"{metric['value']:,.4g} kg", help=metric['basis'])
        steps, evidence=st.tabs(['계산 과정','자료·해석 범위'])
        with steps:
            st.caption(result['document']['method'])
            st.dataframe(result['tables']['계산식에 사용한 전후 값'],hide_index=True,width='stretch',height=94)
        with evidence:
            for note in result['limitations']:st.caption(note)
            for source in result['document']['source_snapshot']['sources']:st.link_button(source['title'],source['url'])
        _downloads(result,back=True,conditions=True)
        return
    replay=result['document'].get('policy_replay',{}) if result['kind']=='forecast_review' else {}
    if replay and ('actions' in replay.get('request',{}) or 'comparison' in replay or 'clock_review' in replay or replay_focus or replay_comparison or replay_choice or replay_clock):
        from .regional_forecast_answer import render_replay
        bundle=_verified_exports(result)
        render_replay(result,focus=replay_focus,comparison=replay_comparison,choice=replay_choice,clock=replay_clock)
        view = replay_choice or {}
        if not any(view.get(key) for key in ('budget_goal', 'rule_comparison', 'forecast_vote', 'action_rule_review', 'response_weight', 'forecast_operation_pair', 'frontier_scope', 'clock_scope')):
            _downloads(result,back=True,conditions=True,resume_policy=resume_policy,verified_bundle=bundle)
        return
    if result['kind']=='forecast_review':
        from .forecast_review_answer import render as render_review
        render_review(result)
        _downloads(result,back=True,conditions=True,resume_policy=resume_policy)
        return
    if result['kind']=='forecast':
        from .forecast_answer import render as render_forecast
        render_forecast(result)
        _downloads(result,back=True,conditions=True,resume_policy=resume_policy)
        return
    if result['kind']=='regional_iam':
        validate_result(result)
        from .compact_regional_iam import render_result
        render_result(result)
        _downloads(result,back=True,conditions=True)
        return
    if result['kind']=='pathway':
        from .policy_pathway_workspace import render_result
        render_result(result);_downloads(result,back=True)
        return
    if result['kind']=='industry_reference':
        from .industrial_reference_result import render as render_reference
        render_reference(result)
        _downloads(result,back=True,conditions=True)
        return
    if result['kind'] == 'incinerator_reference':
        from .incinerator_reference_result import render as render_incinerator
        render_incinerator(result)
        _downloads(result, back=True, conditions=True)
        return
    if result['kind'] in ('shore','voc'):
        validate_result(result)
        from .compact_domain_result import render as render_domain
        render_domain(result);_downloads(result,back=True,conditions=True)
        return
    if result['kind']=='capacity':
        from .compact_review_board import capacity as render
        if review is None:review=_capture_review(result,st.session_state.get('cw_state',{}).get('extraction'))
        if review['result']!=result:raise ValueError('지원 물량과 검토 기록이 다릅니다.')
        render(review);_downloads(result,review=review,back=True,conditions=True)
        return
    if result['kind']=='calendar':
        from .compact_review_board import calendar as render
        if review is None:review=_capture_review(result,st.session_state.get('cw_state',{}).get('extraction'))
        if review['result']!=result:raise ValueError('달력 평가와 검토 기록이 다릅니다.')
        render(review);_downloads(result,review=review,back=True,conditions=True)
        return
    if result['kind']=='requirements':
        from .compact_review_board import requirements as render
        if review is None:review=_capture_review(result,st.session_state.get('cw_state',{}).get('extraction'))
        if review['result']!=result:raise ValueError('필요 지원규모와 검토 기록이 다릅니다.')
        render(review);_downloads(result,review=review,back=True,conditions=True)
        return
    if result['kind']=='portfolio':
        from .adaptive_result_board import render as render_portfolio
        if review is None:review=_capture_review(result,st.session_state.get('cw_state',{}).get('extraction'))
        if review['result']!=result:raise ValueError('현재 실행 정책 계산과 검토 기록이 다릅니다.')
        render_portfolio(review,compact=True)
        _downloads(result,review=review,back=True,conditions=True)
        return
    if result['kind']=='comparison':
        from clicomap.assistant.integrated_policy_tradeoff_question import OPEN, supports
        if tradeoff:
            from .integrated_policy_tradeoff_view import render as render_tradeoff

            validate_result(result)
            render_tradeoff(result['document'],tradeoff,_queue)
            return
        from .adaptive_result_board import render as render_board
        if review is None:review=_capture_review(result,st.session_state.get('cw_state',{}).get('extraction'))
        if review['result']!=result:raise ValueError('현재 계산과 종합 검토 기록이 다릅니다.')
        render_board(review,compact=True,open_tradeoff=(lambda:_queue(OPEN)) if supports(result) else None)
        _downloads(result,review=review,back=True,conditions=True)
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
    _downloads(result)
    left,right=st.columns(2)
    left.button('사용한 조건·근거 확인',key='cw_to_conditions',on_click=lambda:st.session_state.update(cw_next_view='조건·근거'),width='stretch')
    right.button('조건을 바꿔 다시 대화하기',key='cw_to_chat',on_click=lambda:st.session_state.update(cw_next_view='대화'),width='stretch')


def _conditions(state):
    result=state.get('result')
    st.subheader('이번 계산에 사용한 조건')
    if result and result['kind']=='forecast_review':
        from .forecast_review_answer import basis
        basis(result,height=350)
        return
    if result:
        inputs, sources_panel, limits, versions = st.tabs(['입력값', '출처', '해석 범위', '자료 버전'])
        with inputs:
            st.caption('공개 기준값·질문에서 제공한 값·산술 유도·가정을 표시합니다.')
            table=pd.DataFrame(result['inputs'],columns=['label','value','unit','basis','source']).rename(columns=dict(label='항목',value='값',unit='단위',basis='구분',source='근거'))
            table['값']=table['값'].map(_display)
            st.dataframe(table,hide_index=True,width='stretch',height=200)
        with limits,st.container(height=205,border=False):
            for note in result['limitations']:st.markdown('- '+note)
        doc=result['document']
        sources=(doc['evidence']['sources']+doc['evidence']['reused_sources']) if result['kind']=='regional_iam' else doc.get('source_snapshot',{}).get('sources',doc.get('source_snapshot',{}).get('catalog',{}).get('sources',[]))
        with sources_panel,st.container(height=205,border=False):
            if sources or result['kind']=='comparison':
                if result['kind']=='comparison':st.link_button('CAPSS 공식 배출 통계 안내','https://www.air.go.kr/capss/emission/year.do?menuId=29')
                joint=doc.get('versions',{}).get('integrated_inventory',{})
                if isinstance(joint,dict) and isinstance(joint.get('source_url'),str) and urlsplit(joint['source_url']).scheme in ('http','https'):
                    st.link_button('사용한 2023년 공식 상세 배출자료',joint['source_url'])
                for source in sources:
                    if isinstance(source,dict) and isinstance(source.get('url'),str) and urlsplit(source['url']).scheme in ('http','https'):
                        st.link_button(source.get('title',source.get('id','출처 자료'))[:140],source['url'])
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
    if result and result['kind'] in ('road_observation', 'road_cleaning_study', 'road_hourly_case', 'exhaust_balance'):
        return
    cols=st.columns(2)
    cols[0].button('예산 변경하기',key='cw_edit_budget',on_click=_queue,args=('예산을 바꾸고 싶어요',),width='stretch')
    cols[1].button('기간 변경하기',key='cw_edit_period',on_click=_queue,args=('평가기간을 바꾸고 싶어요',),width='stretch')


def _current_result(state, archived, *, split):
    result=state.get('result')
    if not result:
        st.info('아직 이 질문의 계산 결과가 없습니다. 대화에서 필요한 조건을 정리해 주세요.')
        return
    reviews=archived['reviews'] if archived else st.session_state.get('cw_reviews',{})
    revision=str(result_revision(state))
    review=reviews.get(revision)
    if result['kind'] in ('comparison','portfolio','requirements','calendar','capacity') and review is None:
        review=_capture_review(result,state.get('extraction'))
        if not archived:st.session_state.setdefault('cw_reviews',{})[revision]=review
    from clicomap.assistant.integrated_policy_tradeoff_question import scope_for

    replay=state.get('forecast_context') or {}
    with st.container(key='cw_result_body'):
        render_trace(result)
        if split:
            with st.container(key='cw_analysis_split'):
                primary,side=st.columns([3,1],gap='small')
        else:
            primary=st.container()
        with primary,st.container(key='cw_primary_sector'):
            if split:
                st.button('결과 상세',key='cw_sector_open_result',type='tertiary',on_click=analysis_sectors.open_view,args=('결과 상세',))
            _result(result,review,resume_policy=bool(state.get('forecast_policy')),tradeoff=scope_for(result,state),
                    replay_focus=replay.get('replay_diagnostics'),replay_comparison=replay.get('replay_comparison'),
                    replay_choice=replay.get('replay_choice'),replay_clock=replay.get('replay_clock'))
        if split:
            from .answer_presentation import render_calculation_inputs

            with side:
                analysis_sectors.render(result,state,review)
                render_calculation_inputs(result)


def render():
    inject()
    st.session_state.setdefault('cw_state',new_state())
    _history_ready()
    if st.session_state.get('cw_expert'):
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
            navigation,actions=st.columns([3,2],vertical_alignment='center',gap='small')
            with actions,st.container(key='cw_toolbar'):
                new,history,settings=st.columns(3,gap='small')
                with new:
                    if st.button('새 대화',key='cw_new',icon=':material/add:',width='stretch'):
                        _reset_chat();st.rerun()
                with history:_history_menu()
                with settings:config,use_ai=_settings()
        if st.session_state.get('cw_history_error'):st.caption(st.session_state['cw_history_error'])
        resources,errors=_resources()
        for err in errors:st.caption(err)
        pending=st.session_state.pop('cw_pending',None)
        if pending:_send(pending,resources,config,use_ai)
        transition=st.session_state.pop('cw_next_view',None)
        if transition:st.session_state['cw_view']=transition
        st.session_state.setdefault('cw_view','내일 농도' if st.query_params.get('view')=='outlook' else '대화')
        if st.session_state['cw_view']=='AI·계산 검증':st.session_state['cw_view']='모형 검증'
        archived=st.session_state.get('cw_open_analysis')
        state=archived['state'] if archived else st.session_state['cw_state']
        view=st.session_state['cw_view']
        if archived and view!='기록 비교':
            st.info('과거 분석 기록을 보고 있습니다. 질문을 보내면 이 분석의 조건으로 새 대화를 시작하며 원래 기록은 유지합니다.')
        with navigation:analysis_sectors.navigation(view,bool(state.get('result')))
        if view in ('결과','결과 상세'):
            _current_result(state,archived,split=view=='결과')
        elif view=='조건·근거':_conditions(state)
        elif view=='기록 비교':
            from .analysis_record_compare import render as compare_records
            compare_records(st.session_state['cw_history_store'],st.session_state['cw_history_owner'],_open_history)
        elif view=='대기·건강':
            from .regional_iam import render as render_iam
            render_iam(state,compact=True)
        elif view=='내일 농도':
            from .next_day_pm import render as render_outlook
            render_outlook(resources['regions'],analysis_sectors.result_region(state))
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
            if state.get('route')=='pathway' and not archived:
                from .policy_pathway_workspace import render_inputs
                def accept_pathway(request):
                    from clicomap.assistant.pathway_conversation import calculate
                    context=_policy_context(request['region'])
                    updated=calculate(st.session_state['cw_state'],request,context)
                    st.session_state['cw_state']=updated
                    st.session_state['cw_transcript'].extend(deepcopy(updated['messages'][-2:]))
                    _save_history();st.session_state['cw_next_view']='결과';st.rerun()
                with st.expander('세부 실행조건을 표로 편집'):
                    render_inputs(state,resources,accept_pathway)
        if not state['messages'] and not archived and view=='대화':
            with st.container(key='cw_start'):
                introduction,examples=st.columns([5,6],gap='medium',vertical_alignment='center')
                with introduction:_welcome()
                with examples:render_examples()
            with st.container(key='cw_start_actions',horizontal=True):
                _recent_threads()
                _example_sources()
        if state.get('history') and view=='조건·근거':
            with st.expander('이전 계산 기록'):
                selected=st.selectbox('이전 계산 선택',range(len(state['history'])),format_func=lambda i:f"계산 {state['history'][i]['revision']} · {state['history'][i]['result']['title']}",key='cw_history_select')
                old=state['history'][selected]['result']
                st.caption('이전 입력으로 계산한 기록입니다. 현재 질문의 결과와 구분합니다.')
                old_revision=state['history'][selected]['revision']
                st.write(old['summary']);_downloads(old,'cw_past_'+str(old_revision),st.session_state.get('cw_reviews',{}).get(str(old_revision)))
        if view=='대화':_interpretation(state)
        footnote='계획표에서 확인한 실행 조건으로 월별 비용·효과를 계산합니다.' if state.get('route')=='pathway' else '결과를 본 뒤에도 기간·예산·비교할 정책을 이어서 바꿀 수 있습니다.'
        if state.get('route')=='road_hourly_case':footnote='대화에서 비교할 측정소·시각·물질을 바꿀 수 있습니다.'
        if state.get('route')=='exhaust_balance':
            footnote=('대화에서 비교할 물질과 두 계절을 바꿀 수 있습니다.' if state['fields'].get('mode')=='published'
                      else '대화에서 순농도·환기량·가동시간의 기준 대비 비율을 바꿀 수 있습니다.')
        if view=='대기·건강':footnote='공개 연간 사례와 조건부 건강 계산 · 신규 정책에 적용하려면 일치하는 대기모형 근거가 필요합니다.'
        if state.get('route')=='forecast':footnote='보유 날짜의 전망과 관측을 대조합니다. 정책의 예산·시행 조건은 별도로 보존합니다.'
        if state['messages'] and view not in ('내일 농도','대기·건강','모형 검증','기록 비교') and not (view=='결과' and (state.get('result') or {}).get('kind') in ('forecast','forecast_review','pathway','portfolio','comparison','capacity','calendar','requirements','regional_iam','shore','voc','industry_reference')):
            st.markdown('<div class="cw-footnote">'+footnote+'</div>',unsafe_allow_html=True)
        if transition in ('결과','결과 상세','조건·근거','대기·건강','내일 농도','모형 검증','기록 비교'):
            revision=state.get('revision',0)
            revision=revision if type(revision) is int else 0
            # Change only a trusted integer marker so Streamlit reruns this
            # script for consecutive calculations in the same result view.
            marker=f'// cw revision {revision}, {transition}\n'
            st.html(RESULT_FOCUS_SCRIPT.replace('requestAnimationFrame(',marker+'requestAnimationFrame(',1),unsafe_allow_javascript=True)
    # Root-level Streamlit chat input is pinned to the viewport. Evidence and
    # long reports can grow without pushing the composer out of reach.
    placeholder='바꿀 조건이나 더 알고 싶은 내용을 적어주세요.' if state['messages'] else '검토하고 싶은 사업이나 궁금한 점을 적어주세요.'
    prompt=st.chat_input(placeholder,key='cw_message',max_chars=4000)
    if prompt:_send(prompt,resources,config,use_ai)

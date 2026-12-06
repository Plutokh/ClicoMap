"""Real chat/result/reopen/branch journeys, without an external AI request."""
from copy import deepcopy

import pytest
from streamlit.testing.v1 import AppTest
from streamlit.proto.RootContainer_pb2 import RootContainer

from clicomap.dashboard import conversation_workspace as ui
from clicomap.dashboard.conversation_history import HistoryStore,new_id
from clicomap.assistant.portfolio_parse import CONFIRM
from portfolio_support import resources
from municipal_support import context

QUESTION='서울 강남구에서3년 예산1억원으로 NOx를 가장 많이 줄여줘. 버스최대3대 보일러최대60대'


@pytest.fixture
def setup(monkeypatch,tmp_path):
    owner=new_id();path=tmp_path/'history.sqlite3'
    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    monkeypatch.setattr(ui,'_observed_context',lambda *args:context())
    monkeypatch.setattr(ui,'browser_profile',lambda:dict(id=owner,persistent=True))
    monkeypatch.setattr(ui,'HistoryStore',lambda location=None:HistoryStore(path) if location else HistoryStore())
    return owner,path


def app():
    return AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=90).run()


def submit(a,text):
    a.chat_input(key='cw_message').set_value(text).run()
    assert not a.exception


def ready(a):
    submit(a,QUESTION)
    next(b for b in a.button if b.label==CONFIRM).click().run()
    assert not a.exception and a.session_state['cw_state']['result']


def test_new_chat_reopens_full_conversation_review_and_preserves_credentials(setup):
    a=app();a.session_state['llm_api_key']='synthetic-only';ready(a)
    thread=a.session_state['cw_thread_id'];state=deepcopy(a.session_state['cw_state'])
    reviews=deepcopy(a.session_state['cw_reviews'])
    a.button(key='cw_new').click().run()
    assert not a.exception and not a.session_state['cw_state']['messages']
    assert a.session_state['llm_api_key']=='synthetic-only'
    assert len(a.session_state['cw_history_store'].threads(setup[0]))==1
    a.button(key='cw_recent_'+thread).click().run()
    assert not a.exception and a.session_state['cw_state']==state
    assert a.session_state['cw_reviews']==reviews and a.session_state['cw_view']=='대화'
    a.button(key='cw_show_result').click().run()
    a.button(key='cw_result_details').click().run()
    a.radio(key='cw_result_detail_tab').set_value('저장').run()
    assert not a.exception and {d.key for d in a.get('download_button')}=={'cw_html','cw_csv','cw_json'}


def test_brand_returns_home_from_a_result_and_keeps_the_record(setup):
    owner, path = setup
    a = app()
    ready(a)
    thread = a.session_state['cw_thread_id']
    a.button(key='cw_result_details').click().run()
    assert a.session_state['cw_view'] == '결과'
    assert a.radio(key='cw_result_detail_tab').value == '결과 표'
    a.button(key='app_home').click().run()
    assert not a.exception and a.session_state['cw_view'] == '대화'
    assert not a.session_state['cw_state']['messages']
    assert len(a.chat_input) == 1
    assert HistoryStore(path).load(owner, thread)['state']['result']
    assert a.button(key='cw_recent_'+thread)


def test_new_browser_session_can_reopen_analysis_and_branch_without_overwriting_latest(setup):
    owner,path=setup;a=app();ready(a)
    original_thread=a.session_state['cw_thread_id'];old=deepcopy(a.session_state['cw_state']['result'])
    old_analysis=HistoryStore(path).analyses(owner)[0]['id']
    submit(a,'예산5천만원');latest=deepcopy(a.session_state['cw_state']['result'])
    b=app();assert not b.exception and not b.session_state['cw_state']['messages']
    b.selectbox(key='cw_analysis_choice').set_value(old_analysis).run()
    b.button(key='cw_load_analysis').click().run()
    assert not b.exception and b.session_state['cw_view']=='결과'
    assert b.session_state['cw_open_analysis']['state']['result']==old
    assert all('과거 분석 기록을 보고 있습니다' not in x.value for x in b.info)
    submit(b,'단일 정책만')
    assert b.session_state['cw_thread_id']!=original_thread
    assert b.session_state['cw_state']['fields']['budget_million']==100
    assert HistoryStore(path).load(owner,original_thread)['state']['result']==latest
    assert len(HistoryStore(path).threads(owner))==2


def test_opening_a_record_from_comparison_restores_the_selected_pair(setup):
    owner,path=setup
    a=app()
    ready(a)
    first=HistoryStore(path).analyses(owner)[0]['id']
    submit(a,'예산5천만원')
    latest=HistoryStore(path).analyses(owner)[0]['id']
    assert first!=latest
    a.button(key='cw_compare_history').click().run()
    a.text_input(key='cw_compare_query_base').set_value('강남구').run()
    a.selectbox(key='cw_compare_base').set_value(first).run()
    a.selectbox(key='cw_compare_alternative').set_value(latest).run()
    a.button(key='cw_compare_open_base').click().run()
    assert not a.exception and a.session_state['cw_open_analysis_id']==first
    a.button(key='cw_back_to_record_compare').click().run()
    assert not a.exception and a.session_state['cw_view']=='기록 비교'
    assert a.selectbox(key='cw_compare_base').value==first
    assert a.selectbox(key='cw_compare_alternative').value==latest
    assert a.text_input(key='cw_compare_query_base').value=='강남구'


def test_pending_period_can_show_previous_result_then_resume_with_confirmed_budget(setup):
    from clicomap.assistant.conversation_state import calculation_source,result_revision

    a=app()
    submit(a,'서울 강남구에서 3년 동안 예산 1억 원으로 NOx를 가장 많이 줄이는 조합을 추천해 주세요. '
             '경유버스 저감장치 최대 3대, 보일러 최대 60대입니다.')
    assert any('버스 3대 · 보일러 60대' in item.proto.body for item in a.get('html'))
    next(button for button in a.button if button.label==CONFIRM).click().run()
    assert not a.exception
    original = a.session_state['cw_state']
    old_revision = result_revision(original)
    assert original['result']['adapter_request']['fields']['bus_capacity']==3
    submit(a,'예산 5천만 원으로 기간 6~12개월로 바꿔줘.')
    held = a.session_state['cw_state']
    assert a.session_state['cw_view']=='대화' and not held['result']
    assert held['fields']['budget_million']==50 and 'years' in held['pending_recheck']['keys']
    assert any('확인 대기' in item.value for item in a.markdown)
    assert any(f'이 답변의 계산 기록 #{old_revision}' in item.value for item in a.caption)

    a.button(key='cw_period_previous_result').click().run()
    assert not a.exception and a.session_state['cw_view']=='결과'
    assert any(f'직전 확정 계산 기록 #{old_revision}' in item.value for item in a.caption)
    assert any('계산에 적용한 예산 10,000만원' in item.value for item in a.caption)
    assert a.session_state['cw_state']==held

    a.button(key='cw_to_chat').click().run()
    assert a.session_state['cw_view']=='대화'
    submit(a,'3년')
    current = a.session_state['cw_state']
    result = current['result']
    assert a.session_state['cw_view']=='결과' and result_revision(current)>old_revision
    assert result['document']['request']['budget_krw']==50_000_000
    assert result['adapter_request']['fields']['years']==3
    assert result['adapter_request']['fields']['bus_capacity']==3
    proof = calculation_source(current)['extraction']
    assert proof['applied_fields']==result['adapter_request']['fields']
    assert any(step['local_updates'].get('budget_million')==50 for step in proof['prior_steps'])
    assert any('5,000만원 · 평가 기간 3년' in item.value for item in a.caption)
    summary = next(item.value for item in a.caption if item.value.startswith('선택 물량의 NOx'))
    chosen_effect = summary.split('순감축 ',1)[1].removesuffix('kg')

    a.button(key='cw_open_calculation').click().run()
    assert not a.exception
    assert sum('5,000만원 · 평가 기간 3년' in item.value for item in a.caption)>=2
    assert any(f'≈ {chosen_effect} kg' in item.value for item in a.markdown)
    assert any('감축량이 가장 작은 활동 조건' in item.proto.body for item in a.get('html'))


def test_portfolio_candidate_confirmation_opens_chat_from_the_analysis_view(setup):
    a=app()
    submit(a,'서울 강남구에서 차량과 산업을 함께 검토합니다. 예산 8억원에 최소 NOx 2톤과 PM10 1톤을 맞춰줘.')
    submit(a,'비교 기간 1년, 총사업비 기준. 차량 버스장치: 단위 비용 3천만원, 최대 10대, NOx 400kg, PM10 20kg. '
           '산업 민원공장: 단위 비용 2억원, 최대 1곳, NOx 500kg, PM10 900kg.')
    assert a.session_state['cw_view']=='결과'
    baseline=deepcopy(a.session_state['cw_state']['result'])
    a.session_state['cw_next_view']='결과'
    submit(a,'버스에 다는 저감장치의 단가를 20% 줄이고 총예산은 6억원으로 조정해줘.')
    held=a.session_state['cw_state']
    assert a.session_state['cw_view']=='대화' and held['result']==baseline
    assert '버스장치' in held['clarification']['choices'] and held['joint_input_draft']
    submit(a,'버스장치요.')
    assert a.session_state['cw_view']=='결과'
    assert a.session_state['cw_state']['fields']['candidate:버스장치:cost']==24_000_000


def test_owner_isolation_in_actual_history_widgets(setup,monkeypatch):
    a=app();ready(a)
    monkeypatch.setattr(ui,'browser_profile',lambda:dict(id=new_id(),persistent=True))
    b=app()
    assert not b.exception and not any(x.key=='cw_load_thread' for x in b.button)
    assert not any(x.key=='cw_load_analysis' for x in b.button)


def test_code_reload_reopens_store_without_stale_methods_or_record_loss(setup):
    class PreviousStore(HistoryStore):
        def threads(self,owner,query=''):
            return super().threads(owner,query)
    a=app();ready(a);thread=a.session_state['cw_thread_id']
    original=deepcopy(a.session_state['cw_state']['result'])
    a.session_state['cw_history_store']=PreviousStore(setup[1])
    a.run()
    assert not a.exception
    assert a.session_state['cw_history_store'].threads(setup[0],'',0)[0]['id']==thread
    assert a.session_state['cw_state']['result']==original


def test_recommendations_are_policy_decisions_and_audit_follows_chat_controls(setup,monkeypatch):
    from clicomap.assistant import provider
    monkeypatch.setattr(ui,'_settings',lambda:(object(),True))
    monkeypatch.setattr(provider,'request_json',lambda *args,**kwargs:dict(route='portfolio',updates=[]))
    a=app()
    from clicomap.dashboard.policy_workbench import EXAMPLES

    assert all('나라호' not in title+question and '실내' not in title+question for group in EXAMPLES.values() for title,question in group)
    submit(a,'NOx 최소100kg을 가장 적은 공공지원금으로 달성해줘')
    assert a.session_state['cw_state']['fields']['nox_minimum_tonnes']==.1
    main=list(a.main)
    audit=next(x for x in a.expander if x.label=='해석된 조건과 원문 보기')
    choices=[x for x in a.button if (x.key or '').startswith('cw_choice_')]
    assert choices and all(main.index(x)<main.index(audit) for x in choices)
    assert RootContainer.BOTTOM not in a._tree.children
    assert a.chat_input[0] in main
    submit(a,'안녕하세요')
    choices=a.session_state['cw_state']['clarification']['choices']
    assert choices and all('나라호' not in x for x in choices)

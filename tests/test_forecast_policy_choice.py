from copy import deepcopy

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_policy_choice_question import CONFIRM_METHODS, requested_choice
from clicomap.planning.forecast_policy_choice import review
from portfolio_support import resources


QUESTION = ('울산 남구 2026년 1월부터 4월까지 보관 예측으로 공통 평가 기준 PM2.5 35µg/m³ 초과일 때 대응 일정을 비교해줘. '
            '차량 운행제한과 도로 살수. 차량 운행제한은 일당 2천만원, 도로 살수는 일당 800만원. '
            '도로 살수 발동 기준 55µg/m³ 이상. 하루 지연, 예측 상한 기준, 예산 5억원, Timestral만. '
            '같은 날 여러 조치 시행. 차량 운행제한 우선. 차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. '
            '분할 지급: 2026-01-01 1천만원, 2026-04-30 4억9000만원')
TARGET = '예보가 달라져도 기준일에 5일 이상 대응하는 시행안 중 비용이 적은 건 뭐야?'


def ask(state,text,**options):
    return respond(state,text,resources(),today='2026-11-09',**options)


def test_target_scope_leaves_budget_or_period_edits_to_the_request_parser():
    assert requested_choice(TARGET)['minimum']==5
    assert requested_choice('예보가 바뀌어도 기준일에 최소 3일 대응하는 시행안')['minimum']==3
    assert requested_choice('예보가 바뀌어도 어떤 시행안이 나은가')['minimum'] is None
    assert requested_choice(TARGET+' 예산을 1억원으로 바꿔줘') is None
    assert requested_choice(TARGET+' 2025년으로 다시 계산해줘') is None
    assert requested_choice('Timestral 빼고 예보가 바뀌어도 어떤 시행안이 나아?')['exclusions']


def test_target_requires_all_selected_forecasts_and_compares_worst_case_spend():
    def row(plan,method,served,normal,spent):
        return dict(plan_id=plan,plan=plan,model=method,label=method,rule='upper',days=20,observed_events=10,
                    events_served=served,non_events_served=normal,spent_krw=spent)
    doc=dict(request=dict(rules=['upper'],budget_krw=100),scenarios=[
        row('A','first',5,4,70),row('A','second',6,3,80),
        row('B','first',8,1,30),row('B','second',4,2,30),
        row('C','first',5,4,75),row('C','second',6,3,80)])
    result=review(doc,'upper',5)
    assert result['leaders']==['A','C'] and result['lowest_max_spending']==80
    assert result['common_best_response']==[]
    assert [r['models_meeting'] for r in result['records']]==[2,1,2]
    assert [r['frontier'] for r in result['records']]==[True,True,False]
    incomplete=deepcopy(doc)
    incomplete['scenarios'].pop()
    with pytest.raises(ValueError,match='공통 예보'):
        review(incomplete,'upper',5)
    assert review(doc,'upper',11)['eligible_count']==0


def test_single_forecast_reconfirms_then_reapplies_the_requested_target(monkeypatch):
    initial=ask(None,QUESTION)
    assert initial['result'],initial['clarification']
    def forbidden(*args,**kwargs):
        raise AssertionError('The chosen forecast methods are calculated locally')
    monkeypatch.setattr('clicomap.assistant.provider.request_json',forbidden)
    pending=ask(initial,TARGET,use_llm=True,config=object())
    assert pending['result']==initial['result'] and pending['revision']==initial['revision']
    assert '예보 방법 두 가지 이상' in pending['messages'][-1]['content']
    expanded=ask(pending,CONFIRM_METHODS,use_llm=True,config=object())
    assert expanded['result'],expanded['clarification']
    assert expanded['forecast_context']['replay_choice']['minimum']==5
    replay=expanded['result']['document']['policy_replay']
    assert len({row['model'] for row in replay['scenarios']})==4
    old=initial['result']['document']['policy_replay']['request']
    assert {k:v for k,v in replay['request'].items() if k!='model_comparison'}=={k:v for k,v in old.items() if k!='models'}
    assert '기준일 5일 이상' in expanded['messages'][-1]['content']


def test_mobile_ready_result_opens_the_policy_comparison_after_confirmation(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from clicomap.dashboard import conversation_workspace as ui

    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=90).run()
    for text in (QUESTION,TARGET):
        app.chat_input(key='cw_message').set_value(text).run()
        assert not app.exception
    next(button for button in app.button if button.label=='연결된 예보 모두로 계산').click().run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    assert app.tabs[0].label=='시행안의 예보 차이'
    assert any('기준일 5일 이상 대응을 모든 예보에서 충족한 안' in caption.value for caption in app.caption)
    assert any({'시행안','목표 충족 예보'}<=set(frame.value.columns) for frame in app.dataframe)

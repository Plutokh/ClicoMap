from copy import deepcopy

import pytest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.forecast_replay_date_question import COMBINED_REQUEST
from clicomap.planning.forecast_replay_changes import event_delta, paired_changes, pairs
from portfolio_support import resources


QUESTION = ('울산 남구 2026년 1월부터 4월까지 보관 예측으로 공통 평가 기준 PM2.5 35µg/m³ 초과일 때 대응 일정을 비교해줘. '
            '차량 운행제한과 도로 살수. 차량 운행제한은 일당 2천만원, 도로 살수는 일당 800만원. '
            '도로 살수 발동 기준 55µg/m³ 이상. 하루 지연, 예측 상한 기준, 예산 5억원, Timestral만. '
            '같은 날 여러 조치 시행. 차량 운행제한 우선. 차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘.')
RELEASE = ' 분할 지급: 2026-01-01 1천만원, 2026-04-30 4억9000만원'
BOTH = '운영일 제한을 풀고 일괄 지급이면 어느 날에 대응이 달라져?'


def ask(state,text,**options):
    return respond(state,text,resources(),today='2026-11-09',**options)


def test_two_condition_calculation_adds_an_exact_comparator_without_editing_inputs(monkeypatch):
    initial=ask(None,QUESTION+RELEASE)
    assert initial['result'],initial['clarification']
    first=initial['result']['document']['policy_replay']
    confirmed=ask(initial,BOTH)
    assert confirmed['result']==initial['result']
    assert confirmed['forecast_context']['replay_comparison']['axis']=='choice'
    combined=ask(confirmed,'두 조건 함께 계산해줘')
    assert combined['result'],combined['clarification']
    result=combined['result']
    document=result['document']['policy_replay']
    request=deepcopy(document['request'])
    assert request.pop('schedule_comparison')=='combined'
    assert request==first['request']
    assert combined['forecast_context']['replay_comparison']['axis']=='combined'
    assert combined['history'][-1]['result']['seal']==initial['result']['seal']
    base,alt=pairs(document,'combined')[0]
    assert (base['calendar_profile'],base['release_profile'])==('specified','dated')
    assert (alt['calendar_profile'],alt['release_profile'])==('open','upfront')
    assert [r for r in document['daily'] if r['plan_id']!='combined_joint']==first['daily']
    differences=paired_changes(document,(base,alt))
    gained,lost,_=event_delta(differences)
    assert gained-lost==alt['events_served']-base['events_served']
    assert f'추가 대응 {gained}일, 빠진 대응 {lost}일' in combined['messages'][-1]['content']
    assert '두 조건 동시 비교' in exports(result)['html']

    def forbidden(*args,**kwargs):
        raise AssertionError('Repeated viewing uses the existing result')
    monkeypatch.setattr('clicomap.reporting.regional_forecast.build',forbidden)
    repeated=ask(combined,COMBINED_REQUEST)
    assert repeated['result']==result and repeated['revision']==combined['revision']


def test_refuses_uncomputed_joint_change_without_a_different_payout():
    initial=ask(None,QUESTION)
    result=ask(initial,COMBINED_REQUEST)
    assert initial['result'] and result['result']==initial['result']
    assert result['revision']==initial['revision']
    assert '함께 적용한 비교안이 없습니다' in result['messages'][-1]['content']


def test_combined_alternatives_anchor_to_the_first_affected_action():
    from clicomap.reporting.regional_forecast import _response_plans
    request=dict(budget_krw=500,rules=['upper'],allocation='alternatives',
                 actions=[{'action':'traffic','trigger':None,'daily_cost_krw':20},
                          {'action':'water','trigger':None,'daily_cost_krw':8}],
                 availability={'water':{'weekdays':[5,6]}},
                 releases=[{'date':'2026-01-01','account':'shared','amount_krw':100},
                           {'date':'2026-03-01','account':'shared','amount_krw':400}],
                 schedule_comparison='combined')
    cases={r[0]:r for r in _response_plans(request,'2026-01-01','2026-04-30')}
    assert {'water','open_water','upfront_water','combined_water'}<=cases.keys()
    assert cases['combined_water'][2:5]==cases['water'][2:5]
    assert cases['combined_water'][5:]==(
        [{'date':'2026-01-01','account':'shared','amount_krw':500}],'upfront',{},'open')


def test_combined_choice_and_selected_comparison_in_app(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from clicomap.dashboard import conversation_workspace as ui
    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=90).run()
    app.chat_input(key='cw_message').set_value(QUESTION+RELEASE).run()
    app.chat_input(key='cw_message').set_value(BOTH).run()
    assert not app.exception
    next(button for button in app.button if button.label=='두 조건 함께 계산').click().run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    assert any('시작일 전액 지급 + 운영일 제한 해제' in item.value for item in app.caption)
    assert any({'날짜','지정안','두 조건 변경안'}<=set(frame.value.columns) for frame in app.dataframe)
    assert len(app.get('download_button'))==3

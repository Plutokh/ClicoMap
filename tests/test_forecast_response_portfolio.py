from copy import deepcopy
import csv
import io
import json

import pandas as pd
import pytest

from clicomap.assistant.conversation import exports,respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.forecast_response_funding import ADDITIONAL, CLEAR, DEDICATED, TOP_UP, WITHIN
from clicomap.planning import forecast_decision as decision
from clicomap.planning.documents import fingerprint
from portfolio_support import resources


BASE=('울산 남구 2026년 1월부터 4월까지 보관 예측으로 공통 평가 기준 PM2.5 35µg/m³ 초과일 때 대응 일정을 비교해줘. '
      '차량 운행제한과 사업장 가동조정. 차량 운행제한은 일당 2천만원, 사업장 가동조정은 일당 3천만원. '
      '사업장 가동조정 발동 기준 55µg/m³ 이상. 하루 지연, 예측 상한 기준, 예산 5억원, Timestral만.')
TRAFFIC=dict(action='traffic',daily_cost_krw=40,trigger=None)
INDUSTRY=dict(action='industry',daily_cost_krw=60,trigger=dict(threshold=55.,operator='ge'))


def ask(state,text,**kwargs):return respond(state,text,resources(),today='2026-11-08',**kwargs)


def table(predicted=(40,60,70,40)):
    n=len(predicted)
    return pd.DataFrame(dict(date=pd.date_range('2026-01-01',periods=n),horizon=2,predicted=list(predicted),
        previous=[10]*n,observed=[10,60,80,20][:n]))


def test_budget_is_shared_in_calendar_order_and_joint_days_are_counted_once():
    source=table();event=decision.DEFAULT
    stats,days=decision.replay_portfolio(source,event,180,'point',[TRAFFIC,INDUSTRY],'parallel')
    assert stats['response_days']==3 and stats['same_day_actions']==1
    assert stats['events_served']==2 and stats['spent_krw']==180
    assert [r['remaining_krw'] for r in days]==[140,40,0,0]
    assert days[1]['actions']=={'traffic':'responded','industry':'responded'}
    assert days[2]['actions']=={'traffic':'responded','industry':'budget'}
    changed=source.assign(observed=[800,1,1,800])
    _,other=decision.replay_portfolio(changed,event,180,'point',[TRAFFIC,INDUSTRY],'parallel')
    assert [r['actions'] for r in days]==[r['actions'] for r in other]
    _,exclusive=decision.replay_portfolio(source,event,120,'point',[TRAFFIC,INDUSTRY],'exclusive')
    assert exclusive[1]['actions']=={'traffic':'responded','industry':'priority'}


def test_explicit_priority_changes_the_affordable_action_without_reordering_dates():
    source=table((70,70));event=decision.DEFAULT
    _,left=decision.replay_portfolio(source,event,60,'point',[TRAFFIC,INDUSTRY],'parallel')
    _,right=decision.replay_portfolio(source,event,60,'point',[INDUSTRY,TRAFFIC],'parallel')
    assert left[0]['actions']=={'traffic':'responded','industry':'budget'}
    assert right[0]['actions']=={'industry':'responded','traffic':'budget'}
    assert not left[1]['responded'] and not right[1]['responded']


def test_joint_intake_rechecks_mode_and_priority_and_preserves_independent_thresholds(monkeypatch):
    def forbidden(*args,**kwargs):raise AssertionError('Provider is not involved in archived dispatch')
    monkeypatch.setattr('clicomap.assistant.provider.request_json',forbidden)
    state=ask(None,BASE,use_llm=True,config=object())
    assert not state['result'] and '각 조치를 독립 비교' in state['clarification']['choices']
    state=ask(state,'같은 날 여러 조치 시행')
    assert not state['result'] and '우선순위' in state['clarification']['prompt']
    state=ask(state,'차량 운행제한 우선')
    result=state['result'];assert result is not None,state['clarification']
    replay=result['document']['policy_replay'];request=replay['request']
    assert request['allocation']=='parallel' and request['budget_krw']==500_000_000
    assert request['actions']==[dict(action='traffic',daily_cost_krw=20_000_000,trigger=None),
        dict(action='industry',daily_cost_krw=30_000_000,trigger=dict(threshold=55.,operator='ge'))]
    assert result['document']['decision']['threshold']==35
    assert {row['plan_id'] for row in replay['scenarios']}=={'joint','traffic','industry'}
    for plan in replay['scenarios']:
        rows=[r for r in replay['daily'] if r['plan_id']==plan['plan_id']]
        assert len(rows)==120 and sum(r['spent_krw'] for r in rows)==plan['spent_krw']<=500_000_000
        assert sum(r['observed_event'] and r['responded'] for r in rows)==plan['events_served']
        for item in plan['action_counts']:
            assert item['response_days']+item['budget_blocked']+item['priority_blocked']==item['eligible_days']
    edited=ask(state,'예산 1억원으로 바꿔줘')
    assert edited['result']['document']['policy_replay']['request']['actions']==request['actions']
    reprioritized=ask(edited,'우선순위 반대로 바꿔줘')
    updated=reprioritized['result']['document']['policy_replay']['request']
    assert updated['actions']==request['actions'][::-1] and updated['budget_krw']==100_000_000
    return_result=ask(reprioritized,'사업장 가동조정은 발동 기준 60µg/m³ 이상으로 바꿔줘')
    assert return_result['result']['document']['policy_replay']['request']['actions'][0]['trigger']['threshold']==60
    assert return_result['result']['document']['decision']['threshold']==35
    bundle=exports(result)
    rows=list(csv.DictReader(io.StringIO(bundle['csv'].decode('utf-8-sig'))))
    assert len(rows)==360 and set(json.loads(rows[0]['actions']))=={'traffic','industry'}
    assert '조치별 집행' in bundle['html'] and json.loads(bundle['json'])==result
    damaged=deepcopy(result);damaged['document']['policy_replay']['scenarios'][0]['action_counts'][0]['spent_krw']+=1
    damaged.pop('seal');damaged['seal']=fingerprint(damaged)
    with pytest.raises(ValueError):validate_result(damaged)


def test_standalone_comparison_does_not_require_priority_or_reuse_unattributed_cost():
    base=BASE.replace('차량 운행제한은 일당 2천만원, 사업장 가동조정은 일당 3천만원.',
        '차량 운행제한과 사업장 가동조정 일당 2천만원.')
    s=ask(None,base+' 각각 단독 비교')
    assert not s['result'] and '두 조치에 금액 하나' in s['clarification']['prompt']
    s=ask(s,'차량 운행제한 일당 2천만원, 사업장 가동조정 일당 3천만원')
    replay=s['result']['document']['policy_replay']
    assert replay['request']['allocation']=='alternatives'
    assert {r['plan_id'] for r in replay['scenarios']}=={'traffic','industry'}
    unclear=ask(s,'사업장 가동조정은 60µg/m³ 이상으로 바꿔줘')
    assert not unclear['result'] and '공통 평가 기준인지' in unclear['clarification']['prompt']


def test_comparing_costs_together_does_not_commit_to_simultaneous_dispatch():
    s=ask(None,BASE+' 두 조치 비용을 함께 비교해줘.')
    assert s['result'] is None and '같은 날 여러 조치 시행' in s['clarification']['choices']
    s=ask(s,'하루 최대 한 조치 시행')
    assert s['result'] is None and '우선순위' in s['clarification']['prompt']


def test_declined_or_alternative_costs_are_held_until_one_amount_is_clear():
    s=ask(None,BASE+' 같은 날 여러 조치 시행. 차량 운행제한 우선.')
    s=ask(s,'예산 1억원 또는 2억원')
    assert s['result'] is None and '복수 금액' in s['clarification']['prompt']
    s=ask(s,'예산 5억원에서 1억원으로')
    assert s['result']['document']['policy_replay']['request']['budget_krw']==100_000_000
    s=ask(s,'사업장 가동조정 일당 3천만원은 아니야')
    assert s['result'] is None and '다시 알려주세요' in s['clarification']['prompt']
    s=ask(s,'사업장 가동조정 일당 3천만원 말고 2천만원')
    assert s['result']['document']['policy_replay']['request']['actions'][1]['daily_cost_krw']==20_000_000


def test_reopening_a_saved_joint_plan_preserves_its_original_costs_and_thresholds():
    from clicomap.dashboard.conversation_history import HistoryStore,new_id

    original=ask(None,BASE+' 같은 날 여러 조치 시행. 차량 운행제한 우선.')
    revised=ask(original,'예산 1억원으로 바꿔줘')
    store=HistoryStore();owner,thread=new_id(),new_id()
    store.save(owner,thread,revised,{},revised['messages'])
    archived=next(row for row in store.analyses(owner) if row['revision']==original['revision'])
    restored=store.load(owner,archived['id'],analysis=True)['state']
    assert restored['result']==original['result']
    reprioritized=ask(restored,'사업장 가동조정 우선')
    original_request=original['result']['document']['policy_replay']['request']
    current=reprioritized['result']['document']['policy_replay']['request']
    assert current['budget_krw']==500_000_000 and current['actions']==original_request['actions'][::-1]


def test_dashboard_exposes_joint_and_per_action_rows(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from clicomap.dashboard import conversation_workspace as ui

    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=90).run()
    app.chat_input(key='cw_message').set_value(BASE+' 같은 날 여러 조치 시행. 차량 운행제한 우선.').run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    assert {'대응 비교','날짜별 일정','조치별 집행','근거·가정'}<={tab.label for tab in app.tabs}
    assert any('조합' in item for item in app.dataframe[0].value['시행안'])
    assert any({'조치','우선순위로 미시행'}<=set(frame.value.columns) for frame in app.dataframe)


JOINT=BASE+' 같은 날 여러 조치 시행. 차량 운행제한 우선.'


def setup_reserved():
    state=ask(None,JOINT)
    return ask(state,'총예산 5억원 중 사업장 가동조정 전용 재원 1억2500만원을 남겨줘. 부족하면 공통 예산으로 보태줘.')


def test_reserve_scope_and_top_up_are_confirmed_separately(monkeypatch):
    def forbidden(*args,**kwargs):raise AssertionError('The provider does not read or distribute funds')
    monkeypatch.setattr('clicomap.assistant.provider.request_json',forbidden)
    initial=ask(None,JOINT)
    pending=ask(initial,'사업장 가동조정 전용 재원 1억2500만원',use_llm=True,config=object())
    assert not pending['result'] and WITHIN in pending['clarification']['choices']
    assert pending['forecast_context']['replay_fields']['budget_krw']==500_000_000
    pending=ask(pending,WITHIN)
    assert not pending['result'] and pending['clarification']['choices']==[TOP_UP,DEDICATED]
    complete=ask(pending,TOP_UP)
    assert complete['result'] is not None,complete['clarification']
    result=complete['result'];r=result['document']['policy_replay']
    assert r['request']['funding']=={'reserves_krw':{'industry':125_000_000},'top_up':'shared'}
    assert r['request']['budget_krw']==500_000_000
    plans={row['plan_id']:row for row in r['scenarios']}
    assert set(plans)=={'joint_reserved','joint','traffic','industry'}
    reserved,plain=plans['joint_reserved'],plans['joint']
    assert (reserved['response_days'],reserved['events_served'],reserved['spent_krw'])==(22,5,480_000_000)
    assert (plain['response_days'],plain['events_served'],plain['spent_krw'])==(25,2,500_000_000)
    assert reserved['funding_accounts']==[
        dict(account='shared',initial_krw=375_000_000,spent_krw=360_000_000,remaining_krw=15_000_000),
        dict(account='industry',initial_krw=125_000_000,spent_krw=120_000_000,remaining_krw=5_000_000),
    ]
    rows=[row for row in r['daily'] if row['plan_id']=='joint_reserved']
    assert all(row['remaining_krw']==row['shared_remaining_krw']+sum(row['reserved_remaining_krw'].values()) for row in rows)
    bundle=exports(result)
    lines=list(csv.DictReader(io.StringIO(bundle['csv'].decode('utf-8-sig'))))
    assert len(lines)==480 and json.loads(lines[0]['reserved_remaining_krw'])['industry']==125_000_000
    assert '재원별 집행과 잔액' in bundle['html'] and json.loads(bundle['json'])==result


def test_unattributed_reserve_never_overwrites_total_and_extra_needs_final_total():
    s=ask(None,JOINT)
    s=ask(s,'전용 예산 1억원')
    assert not s['result'] and '어느 조치' in s['clarification']['prompt']
    assert s['forecast_context']['replay_fields']['budget_krw']==500_000_000
    s=ask(s,'사업장 가동조정 전용 예산 1억원')
    s=ask(s,ADDITIONAL)
    assert not s['result'] and '최종 총예산' in s['clarification']['prompt']
    s=ask(s,'최종 총예산 6억원')
    s=ask(s,DEDICATED)
    assert s['result'] is not None,s['clarification']
    r=s['result']['document']['policy_replay']['request']
    assert r['budget_krw']==600_000_000 and r['funding']=={'reserves_krw':{'industry':100_000_000},'top_up':'dedicated'}


def test_bare_budget_reduction_keeps_reserve_until_explicitly_released():
    s=setup_reserved();assert s['result'],s['clarification']
    s=ask(s,'총예산 1억원으로 줄여줘')
    assert s['result'] is None and '전용 재원의 합' in s['clarification']['prompt']
    s=ask(s,CLEAR)
    assert s['result'],s['clarification']
    r=s['result']['document']['policy_replay']['request']
    assert 'funding' not in r and r['budget_krw']==100_000_000


def test_excluding_an_earmarked_action_requires_acknowledging_its_funds():
    s=setup_reserved()
    s=ask(s,'사업장 가동조정은 빼줘')
    assert not s['result'] and '조치가 시행안에 빠져' in s['clarification']['prompt']
    s=ask(s,'사업장 가동조정 전용 재원 0원')
    assert s['result'],s['clarification']
    r=s['result']['document']['policy_replay']['request']
    assert r['action']=='traffic' and 'funding' not in r


def test_shared_top_up_and_dedicated_only_keep_accounts_separate():
    frame=table((70,70));funding=dict(reserves_krw={'industry':35},top_up='shared')
    joint,rows=decision.replay_portfolio(frame,decision.DEFAULT,140,'point',[TRAFFIC,INDUSTRY],'parallel',funding=funding)
    assert rows[0]['actions']=={'traffic':'responded','industry':'responded'}
    assert rows[0]['shared_remaining_krw']==40 and rows[0]['reserved_remaining_krw']=={'industry':0}
    assert joint['spent_krw']==140
    dedicated,rows=decision.replay_portfolio(frame,decision.DEFAULT,140,'point',[TRAFFIC,INDUSTRY],'parallel',
                                            funding=dict(funding,top_up='dedicated'))
    assert rows[0]['actions']=={'traffic':'responded','industry':'budget'}
    assert rows[-1]['reserved_remaining_krw']=={'industry':35} and dedicated['spent_krw']==80


def test_reserves_can_be_changed_individually_and_conflicting_top_up_is_held():
    s=ask(None,JOINT)
    s=ask(s,'총예산 5억원 중 차량 운행제한 전용 재원 2억원, 사업장 가동조정 전용 예산 1억원. 공통 예산으로 보태줘. 공통 예산은 쓰지 마.')
    assert not s['result'] and s['clarification']['choices']==[TOP_UP,DEDICATED]
    s=ask(s,'전용 예산이 부족해도 공통 예산은 보태지 마')
    assert s['result'],s['clarification']
    assert s['result']['document']['policy_replay']['request']['funding']['reserves_krw']=={'traffic':200_000_000,'industry':100_000_000}
    s=ask(s,'사업장 가동조정 전용 재원을 해제해줘')
    assert s['result'],s['clarification']
    assert s['result']['document']['policy_replay']['request']['funding']['reserves_krw']=={'traffic':200_000_000}
    s=ask(s,'전용 재원은 전부 공통 예산으로 돌려줘')
    assert s['result'],s['clarification']
    assert 'funding' not in s['result']['document']['policy_replay']['request']


def test_combining_full_release_and_new_reserve_does_not_overwrite_the_total():
    s=setup_reserved()
    s=ask(s,'전용 재원은 전부 해제하고 차량 운행제한 전용 예산 1억원')
    assert s['result'] is None and s['clarification']['choices']==[CLEAR]
    assert s['forecast_context']['replay_fields']['budget_krw']==500_000_000
    s=ask(s,'차량 운행제한 전용 예산 1억원')
    assert s['result'],s['clarification']
    funding=s['result']['document']['policy_replay']['request']['funding']
    assert funding['reserves_krw']=={'traffic':100_000_000,'industry':125_000_000}


def test_reopening_a_reserved_result_keeps_accounts_and_accepts_later_changes():
    from clicomap.dashboard.conversation_history import HistoryStore,new_id

    s=setup_reserved();revision=s['revision'];saved=s['result']
    changed=ask(s,'총예산 6억원으로 바꿔줘')
    store=HistoryStore();owner,thread=new_id(),new_id()
    store.save(owner,thread,changed,{},changed['messages'])
    record=next(item for item in store.analyses(owner) if item['revision']==revision)
    restored=store.load(owner,record['id'],analysis=True)['state']
    assert restored['result']==saved
    changed=ask(restored,DEDICATED)
    assert changed['result'],changed['clarification']
    request=changed['result']['document']['policy_replay']['request']
    assert request['budget_krw']==500_000_000
    assert request['funding']=={'reserves_krw':{'industry':125_000_000},'top_up':'dedicated'}


def test_dashboard_shows_the_reserved_balance_and_shared_comparator(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from clicomap.dashboard import conversation_workspace as ui
    from portfolio_support import resources

    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=90).run()
    app.chat_input(key='cw_message').set_value(JOINT).run()
    app.chat_input(key='cw_message').set_value('총예산 5억원 중 사업장 가동조정에 1억2500만원을 따로 남겨줘. 부족하면 공통 예산에서 보태줘.').run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    assert '재원 잔액' in {tab.label for tab in app.tabs}
    assert any('전용 재원 적용' in name for name in app.dataframe[0].value['시행안'])
    assert any({'재원','잔액(원)'}<=set(frame.value.columns) for frame in app.dataframe)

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


def test_daily_cap_resets_and_partially_funds_a_joint_day_in_priority_order():
    source = table((70, 70, 70, 70))
    stats, days = decision.replay_portfolio(source, decision.DEFAULT, 120, 'point', [TRAFFIC, INDUSTRY],
                                           'parallel', per_alert_budget_krw=60)
    assert [row['spent_krw'] for row in days] == [40, 40, 40, 0]
    assert [row['daily_budget_remaining_krw'] for row in days] == [20, 20, 20, 60]
    assert days[1]['actions'] == {'traffic': 'responded', 'industry': 'daily_limit'}
    assert days[3]['actions'] == {'traffic': 'budget', 'industry': 'budget'}
    assert stats['events_served'] == 2 and stats['events_missed_by_daily_limit'] == 0
    assert stats['action_counts'][1]['daily_limit_blocked'] == 3
    _, opposite = decision.replay_portfolio(source, decision.DEFAULT, 120, 'point', [INDUSTRY, TRAFFIC],
                                             'parallel', per_alert_budget_krw=60)
    assert [row['spent_krw'] for row in opposite] == [60, 60, 0, 0]
    assert opposite[1]['actions'] == {'industry': 'responded', 'traffic': 'daily_limit'}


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


PHASED_JOINT=BASE+' 같은 날 여러 조치 시행. 차량 운행제한 우선.'
PHASED_BACK='지급 일정: 2026-01-01 1억원, 2026-02-01 1억원, 2026-03-01 1억원, 2026-04-01 2억원'


def test_phased_dispatch_uses_only_released_accounts_and_observations_cannot_change_it():
    releases=[dict(date=when,account=account,amount_krw=amount) for when,account,amount in
              [('2026-01-02','shared',40),('2026-01-03','industry',60),('2026-01-04','shared',80)]]
    funding=dict(reserves_krw={'industry':60},top_up='dedicated')
    frame=table((70,70,70,70))
    stats,daily=decision.replay_portfolio(frame,decision.DEFAULT,180,'point',[TRAFFIC,INDUSTRY],
                                          'parallel',funding=funding,releases=releases)
    assert [row['actions'] for row in daily]==[{'traffic':'release','industry':'release'},
        {'traffic':'responded','industry':'release'},{'traffic':'release','industry':'responded'},
        {'traffic':'responded','industry':'budget'}]
    assert [row['released_today_krw'] for row in daily]==[0,40,60,80]
    assert [row['unreleased_krw'] for row in daily]==[180,140,80,0]
    assert [row['available_krw'] for row in daily]==[0,0,0,40]
    assert stats['spent_krw']==140 and stats['release_blocked']==1
    assert all(row['available_krw']+row['unreleased_krw']==row['remaining_krw'] for row in daily)
    _,perturbed=decision.replay_portfolio(frame.assign(observed=200-frame.observed),decision.DEFAULT,180,'point',
                                          [TRAFFIC,INDUSTRY],'parallel',funding=funding,releases=releases)
    assert [row['actions'] for row in perturbed]==[row['actions'] for row in daily]


def test_phased_replay_matches_frozen_trial_and_exports_the_cash_ledger(monkeypatch):
    def forbidden(*args,**kwargs):raise AssertionError('Phased budgets are settled locally')
    monkeypatch.setattr('clicomap.assistant.provider.request_json',forbidden)
    s=ask(None,PHASED_JOINT+'. '+PHASED_BACK,use_llm=True,config=object())
    assert s['result'],s['clarification']
    result=s['result'];d=result['document'];replay=d['policy_replay'];req=replay['request']
    assert (d['start'],d['end'],req['budget_krw'])==('2026-01-01','2026-04-30',500_000_000)
    plans={row['plan_id']:row for row in replay['scenarios']}
    assert set(plans)=={'joint','upfront_joint','traffic','industry'}
    assert (plans['joint']['events_served'],plans['upfront_joint']['events_served'])==(1,2)
    assert plans['joint']['spent_krw']==500_000_000 and plans['upfront_joint']['release_blocked']==0
    for row in plans.values():
        assert row['events_served']+sum(row[key] for key in ('events_missed_by_rule','events_missed_by_budget',
             'events_missed_by_release'))==row['observed_events']
    bundle=exports(result)
    rows=list(csv.DictReader(io.StringIO(bundle['csv'].decode('utf-8-sig'))))
    assert len(rows)==480 and {'released_today_krw','available_krw','unreleased_krw'}<=rows[0].keys()
    assert '지급 일정과 재원' in bundle['html'] and json.loads(bundle['json'])==result
    corrupted=deepcopy(result);corrupted['document']['policy_replay']['daily'][0]['available_krw']+=1
    corrupted.pop('seal');corrupted['seal']=fingerprint(corrupted)
    with pytest.raises(ValueError):validate_result(corrupted)


def test_month_only_rechecks_and_payment_edit_does_not_replace_window():
    s=ask(None,PHASED_JOINT)
    s=ask(s,'분할 지급: 1월 1억원, 2월 4억원')
    assert not s['result'] and s['clarification']['choices']==['각 월 첫날에 지급']
    s=ask(s,'각 월 첫날에 지급')
    assert s['result'],s['clarification']
    assert [row['date'] for row in s['result']['document']['policy_replay']['request']['releases']]==['2026-01-01','2026-02-01']
    s=ask(s,'2월 1일 지급액을 3억원으로 바꿔줘')
    assert not s['result'] and '합이 총예산과 다릅니다' in s['clarification']['prompt']
    assert s['forecast_context']['replay_fields']['window']==['2026-01-01','2026-04-30']
    s=ask(s,'총예산 4억원으로 바꿔줘')
    assert s['result'],s['clarification']
    request=s['result']['document']['policy_replay']['request']
    assert [row['amount_krw'] for row in request['releases']]==[100_000_000,300_000_000]
    s=ask(s,'지급 일정: 1월 1일 1억원, 2월 15일 3억원, 총예산 4억원')
    assert s['result'],s['clarification']
    s=ask(s,'2월 지급액을 2억원으로 바꿔줘. 총예산 3억원')
    assert s['result'],s['clarification']
    assert s['result']['document']['policy_replay']['request']['releases'][-1]=={
        'date':'2026-02-15','account':'shared','amount_krw':200_000_000}
    s=ask(s,'지급 일정: 2월 1일 1억원, 2월 15일 2억원')
    assert s['result'],s['clarification']
    s=ask(s,'2월 지급액을 3억원으로 바꿔줘')
    assert not s['result'] and '지급일 하나를' in s['clarification']['prompt']


def test_phased_funding_comparators_keep_timing_and_reconcile_named_accounts():
    s=ask(None,PHASED_JOINT)
    s=ask(s,'총예산 5억원 중 사업장 가동조정 전용 재원 1억2500만원. 전용액만 사용해줘.')
    assert s['result'],s['clarification']
    s=ask(s,'지급 일정: 1월 1일 3억7500만원, 3월 1일 1억2500만원')
    assert not s['result'] and '재원별 합계' in s['clarification']['prompt']
    s=ask(s,'지급 일정: 1월 1일 공통 3억7500만원, 3월 1일 사업장 가동조정 전용 1억2500만원')
    assert s['result'],s['clarification']
    replay=s['result']['document']['policy_replay']
    assert {r['plan_id'] for r in replay['scenarios']}=={'joint_reserved','upfront_joint_reserved','joint','traffic','industry'}
    march={r['plan_id']:r for r in replay['daily'] if r['date']=='2026-03-01'}
    assert all(r['released_today_krw']==125_000_000 for key,r in march.items() if not key.startswith('upfront_'))
    assert march['upfront_joint_reserved']['released_today_krw']==0
    jan={r['plan_id']:r for r in replay['daily'] if r['date']=='2026-01-01'}
    assert jan['joint_reserved']['reserved_remaining_krw']=={'industry':0}
    assert jan['joint']['cumulative_release_krw']==375_000_000
    s=ask(s,'지급 일정: 1월 1일 공통 3억7500만원, 1월 1일 사업장 가동조정 전용 1억2500만원')
    assert s['result'],s['clarification']
    assert all(r['release_profile']=='dated' for r in s['result']['document']['policy_replay']['scenarios'])


def test_unusable_schedule_phrases_hold_for_explicit_dates_or_reset():
    s=ask(None,PHASED_JOINT)
    s=ask(s,'지급 일정은 나중에 분할 지급할게')
    assert not s['result'] and '지급일과 금액' in s['clarification']['prompt']
    s=ask(s,'지급 일정: 2026-02-30 5억원')
    assert not s['result'] and '달력에 없는' in s['clarification']['prompt']
    s=ask(s,'지급 일정: 2026-02-01 2억원, 2026-02-01 3억원')
    assert not s['result'] and '하나로 합쳐' in s['clarification']['prompt']
    s=ask(s,PHASED_BACK)
    assert s['result'],s['clarification']
    s=ask(s,'비교 시작일에 전액 지급하지 말고 나눠 지급해줘')
    assert not s['result'] and '지급일과 금액' in s['clarification']['prompt']
    s=ask(s,'비교 시작일에 전액 지급')
    assert s['result'] and 'releases' not in s['result']['document']['policy_replay']['request']


def test_reopening_dated_replay_preserves_calendar_in_followups():
    from clicomap.dashboard.conversation_history import HistoryStore,new_id

    original=ask(None,PHASED_JOINT+'. '+PHASED_BACK)
    changed=ask(original,'비교 시작일에 전액 지급')
    store=HistoryStore();owner,thread=new_id(),new_id()
    store.save(owner,thread,changed,{},changed['messages'])
    item=next(row for row in store.analyses(owner) if row['revision']==original['revision'])
    restored=store.load(owner,item['id'],analysis=True)['state']
    new=ask(restored,'차량 운행제한 일당 1천만원')
    assert new['result'],new['clarification']
    assert new['result']['document']['policy_replay']['request']['releases']==original['result']['document']['policy_replay']['request']['releases']


def test_one_action_can_compare_payments_and_the_dashboard_keeps_a_date_tab(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from clicomap.dashboard import conversation_workspace as ui
    from portfolio_support import resources

    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=90).run()
    app.chat_input(key='cw_message').set_value(
        '울산 남구 2026년 1월부터 4월까지 보관 예측으로 PM2.5 35µg/m³ 초과 때만 차량 운행제한을 시행하면 대응 일정을 비교해줘. '
        '하루 지연, 예측 상한 기준, 예산 5억원, 일당 2천만원, Timestral만. 분할 지급 1월 1일 2억원 지급하고 3월 1일 3억원 지급.').run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    assert {'대응 비교','날짜별 일정','지급 일정','근거·가정'}<={tab.label for tab in app.tabs}
    assert set(app.dataframe[0].value['지급 기준'])=={'지정 일정','시작일 전액'}
    assert any({'지급일','지급액(원)'}<=set(frame.value.columns) for frame in app.dataframe)


CALENDAR_JOINT=BASE.replace('사업장 가동조정','도로 살수').replace('일당 3천만원','일당 800만원')+\
    ' 같은 날 여러 조치 시행. 차량 운행제한 우선.'
CALENDAR_EDIT='차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘.'


def test_operating_day_does_not_consume_released_funds_and_has_a_distinct_reason():
    import pandas as pd

    frame=table((70,70,70,70)).assign(date=pd.date_range('2026-01-02',periods=4))
    releases=[dict(date='2026-01-03',account='shared',amount_krw=60),dict(date='2026-01-05',account='shared',amount_krw=60)]
    availability={'traffic':{'weekdays':list(range(5))},'industry':{'weekdays':[5,6],'windows':[['2026-01-03','2026-01-03']]}}
    stats,daily=decision.replay_portfolio(frame,decision.DEFAULT,120,'point',[TRAFFIC,INDUSTRY],'parallel',
                                          releases=releases,availability=availability)
    assert [row['reason'] for row in daily]==['release','responded','calendar','responded']
    assert daily[2]['spent_krw']==0 and daily[2]['actions']=={'traffic':'calendar','industry':'calendar'}
    assert stats['calendar_blocked']==1 and stats['events_missed_by_calendar']==1 and stats['spent_krw']==100
    _,modified=decision.replay_portfolio(frame.assign(observed=300-frame.observed),decision.DEFAULT,120,'point',
        [TRAFFIC,INDUSTRY],'parallel',releases=releases,availability=availability)
    assert [row['actions'] for row in modified]==[row['actions'] for row in daily]


def test_each_action_gets_its_own_weekdays_and_an_equal_budget_comparator(monkeypatch):
    from datetime import date

    def forbidden(*args,**kwargs):raise AssertionError('Operating weekdays use verified local inputs')
    monkeypatch.setattr('clicomap.assistant.provider.request_json',forbidden)
    s=ask(None,CALENDAR_JOINT+'. '+CALENDAR_EDIT,use_llm=True,config=object())
    assert s['result'],s['clarification']
    result=s['result'];replay=result['document']['policy_replay'];request=replay['request']
    assert request['availability']=={'traffic':{'weekdays':[0,1,2,3,4]},'water':{'weekdays':[5,6]}}
    plans={row['plan_id']:row for row in replay['scenarios']}
    assert set(plans)=={'joint','open_joint','traffic','water'} and plans['open_joint']['calendar_blocked']==0
    assert plans['joint']['spent_krw']<=request['budget_krw'] and plans['joint']['same_day_actions']==0
    for row in replay['daily']:
        if row['plan_id']!='joint':continue
        day=date.fromisoformat(row['date']).weekday()
        assert row['actions']['water' if day<5 else 'traffic']!='responded'
    for case in plans.values():
        assert case['events_served']+sum(case[key] for key in ('events_missed_by_rule','events_missed_by_calendar',
            'events_missed_by_budget'))==case['observed_events']
    bundle=exports(result)
    assert '조치별 운영일' in bundle['html'] and json.loads(bundle['json'])==result
    lines=list(csv.DictReader(io.StringIO(bundle['csv'].decode('utf-8-sig'))))
    assert len(lines)==480 and any('calendar' in line['actions'] for line in lines)


def test_bare_weekday_is_confirmed_and_calendar_is_preserved_on_budget_edit():
    s=ask(None,CALENDAR_JOINT)
    s=ask(s,'주말에만 시행해줘')
    assert not s['result'] and '어느 조치' in s['clarification']['prompt']
    s=ask(s,'모든 조치는 주말에만')
    assert s['result'],s['clarification']
    s=ask(s,'차량 운행제한은 월·수·금요일에만')
    assert s['result'],s['clarification']
    request=s['result']['document']['policy_replay']['request']
    assert request['availability']=={'traffic':{'weekdays':[0,2,4]},'water':{'weekdays':[5,6]}}
    s=ask(s,'예산 3억원으로 줄여줘')
    assert s['result']['document']['policy_replay']['request']['availability']==request['availability']
    s=ask(s,'매일 시행해줘')
    assert not s['result'] and '예보 기준을 유지' in s['clarification']['prompt']
    s=ask(s,'차량 운행제한 운영일 제한 해제')
    assert s['result']['document']['policy_replay']['request']['availability']=={'water':{'weekdays':[5,6]}}
    s=ask(s,'모든 조치의 운영일 제한 해제')
    assert 'availability' not in s['result']['document']['policy_replay']['request']


def test_noncontiguous_windows_intersect_weekdays_and_leave_the_review_period_unchanged():
    from datetime import date

    s=ask(None,CALENDAR_JOINT+'. '+CALENDAR_EDIT)
    s=ask(s,'차량 운행제한 운영일: 2026-01-01~2026-01-16, 2026-03-01~2026-03-12')
    assert s['result'],s['clarification']
    doc=s['result']['document'];replay=doc['policy_replay']
    assert (doc['start'],doc['end'])==('2026-01-01','2026-04-30')
    assert len(replay['request']['availability']['traffic']['windows'])==2
    for row in replay['daily']:
        if row['plan_id']!='joint' or row['actions']['traffic']!='responded':continue
        assert date.fromisoformat(row['date']).weekday()<5
        assert ('2026-01-01'<=row['date']<='2026-01-16') or ('2026-03-01'<=row['date']<='2026-03-12')
    s=ask(s,'차량 운행제한 운영일: 2026-03-01~2026-03-12, 2026-03-08~2026-03-20')
    assert not s['result'] and '범위가 겹칩니다' in s['clarification']['prompt']
    s=ask(s,'차량 운행제한 운영일: 2026-04-20~2026-05-02')
    assert not s['result'] and '전체 비교 기간 안' in s['clarification']['prompt']
    s=ask(s,'차량 운행제한 운영일: 2026-04-20~2026-04-30')
    assert s['result'],s['clarification']


def test_phased_and_calendar_comparators_change_one_condition_each():
    s=ask(None,CALENDAR_JOINT+'. '+CALENDAR_EDIT+' 분할 지급: 2026-01-01 2억원, 2026-03-01 3억원')
    assert s['result'],s['clarification']
    replay=s['result']['document']['policy_replay'];rows={row['plan_id']:row for row in replay['scenarios']}
    assert rows['joint']['release_profile']==rows['open_joint']['release_profile']=='dated'
    assert rows['joint']['calendar_profile']==rows['upfront_joint']['calendar_profile']=='specified'
    assert rows['upfront_joint']['release_profile']=='upfront' and rows['open_joint']['calendar_profile']=='open'
    march={row['plan_id']:row for row in replay['daily'] if row['date']=='2026-03-01'}
    assert march['joint']['released_today_krw']==march['open_joint']['released_today_krw']==300_000_000
    assert march['upfront_joint']['released_today_krw']==0


def test_an_unsupported_recurrence_does_not_sneak_in_a_weekday():
    s=ask(None,CALENDAR_JOINT)
    s=ask(s,'차량 운행제한은 격주 토요일에만 시행해줘')
    assert not s['result'] and '선택한 조치들을 하루 단위로 비교' in s['clarification']['choices']
    s=ask(s,'선택한 조치들을 하루 단위로 비교')
    assert s['result'] and 'availability' not in s['result']['document']['policy_replay']['request']


def test_operating_day_result_has_a_compact_tab_and_missed_day_column(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from clicomap.dashboard import conversation_workspace as ui
    from portfolio_support import resources

    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=90).run()
    app.chat_input(key='cw_message').set_value(CALENDAR_JOINT+'. '+CALENDAR_EDIT).run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    assert {'운영일','날짜별 일정','대응 비교'}<={tab.label for tab in app.tabs}
    assert {'운영 기준','운영일로 놓침'}<=set(app.dataframe[0].value.columns)
    assert any({'조치','운영 가능일'}<=set(frame.value.columns) for frame in app.dataframe)


MODEL_COMPARISON_JOINT=CALENDAR_JOINT.replace(', Timestral만.','.')+'. '+CALENDAR_EDIT
MODEL_COMPARISON_REQUEST='같은 운영안에서 예보 방법 비교'


def test_paired_model_view_holds_plan_clock_and_rule_constant_and_uses_observed_event_scores(monkeypatch):
    from clicomap.data_access.regional_forecast import load
    import numpy as np

    def forbidden(*args,**kwargs):raise AssertionError('Comparison uses the frozen local evidence')
    monkeypatch.setattr('clicomap.assistant.provider.request_json',forbidden)
    initial=MODEL_COMPARISON_JOINT.replace('예측 상한 기준','점예측과 예측 상한 비교')
    initial+=' 분할 지급: 2026-01-01 2억원, 2026-03-01 3억원. '+MODEL_COMPARISON_REQUEST
    s=ask(None,initial,use_llm=True,config=object())
    assert s['result'],s['clarification']
    result=s['result'];doc=result['document'];replay=doc['policy_replay'];review=replay['comparison']
    assert replay['request']['model_comparison']=='decision' and review['horizon']==2
    assert set(review['methods'])=={'timestral_pm','boosted_pm','ridge_pm','persistence'}
    lookup={(row['plan_id'],row['rule'],row['model']):row for row in replay['scenarios']}
    assert len(review['groups'])==10
    for group in review['groups']:
        assert group['event_days']==13 and group['observed_days']==120
        assert {row['model'] for row in group['cases']}==set(review['methods'])
        for row in group['cases']:
            source=lookup[group['plan_id'],group['rule'],row['model']]
            assert (row['served'],row['other_days'],row['spent_krw'])==(source['events_served'],source['non_events_served'],source['spent_krw'])
    frame,_,cost=load()
    source=frame.loc[frame.region.eq('31140')&frame.horizon.eq(2)&frame.model.eq('timestral_pm')&
                     frame.date.between('2026-01-01','2026-04-30')&frame.observed.gt(35)]
    y=source.observed.to_numpy();lo=source.lower.to_numpy();hi=source.upper.to_numpy()
    expected=float((hi-lo+20*np.maximum(lo-y,0)+20*np.maximum(y-hi,0)).mean())
    timestral=review['methods']['timestral_pm']
    assert timestral['event_score']['interval_score']==pytest.approx(expected)
    assert timestral['event_score']['hits']==int(np.sum((lo<=y)&(y<=hi)))
    assert timestral['timing']['single_median_ms']==next(row['single_median_ms'] for row in cost['records']
                                                        if (row['model'],row['horizon'])==('timestral_pm',2))
    downloaded=exports(result)
    assert '같은 운영안의 예보 비교' in downloaded['html'] and '별도 CPU 추론 측정' in downloaded['html']
    assert json.loads(downloaded['json'])==result
    forged=deepcopy(result);forged['document']['policy_replay']['comparison']['groups'][0]['cases'][0]['spent_krw']+=1
    forged.pop('seal');forged['seal']=fingerprint(forged)
    with pytest.raises(ValueError):validate_result(forged)


def test_single_method_requires_an_explicit_comparator_and_budget_edits_preserve_model_mode():
    s=ask(None,CALENDAR_JOINT+'. '+CALENDAR_EDIT)
    assert s['result'],s['clarification']
    s=ask(s,MODEL_COMPARISON_REQUEST)
    assert not s['result'] and '연결된 예보 방법 모두 비교' in s['clarification']['choices']
    s=ask(s,'연결된 예보 방법 모두 비교')
    assert s['result'],s['clarification']
    r=s['result']['document']['policy_replay'];assert len(r['comparison']['methods'])==4
    s=ask(s,'총예산 3억원으로 바꿔줘')
    assert s['result'],s['clarification']
    current=s['result']['document']['policy_replay']
    assert current['request']['availability']==r['request']['availability']
    assert current['request']['budget_krw']==300_000_000 and 'comparison' in current
    s=ask(s,'Timestral만 보여줘')
    assert s['result'],s['clarification']
    current=s['result']['document']['policy_replay']
    assert 'comparison' not in current and current['request']['models']==['timestral_pm']


def test_legacy_weather_reports_missing_timing_and_no_events_cannot_be_ranked():
    from clicomap.reporting.forecast_replay_comparison import comparison_rows

    initial=MODEL_COMPARISON_JOINT.replace('하루 지연','전날 관측까지').replace('35µg/m³','999µg/m³')
    s=ask(None,initial+' '+MODEL_COMPARISON_REQUEST)
    assert s['result'],s['clarification']
    review=s['result']['document']['policy_replay']['comparison']
    assert review['horizon']==1 and review['methods']['selected_weather']['timing'] is None
    group=review['groups'][0]
    assert group['event_days']==0 and all(row['standing']=='incomplete' for row in group['cases'])
    assert all(row['기준일 포함']=='해당일 없음' for row in comparison_rows(review,group,'accuracy'))
    assert comparison_rows(review,group,'runtime')[-1]['1건 중앙값(ms)']=='미측정'
    assert '해당한 날이 0일' in s['result']['summary']


def test_question_selects_the_metric_view_and_history_preserves_it():
    from clicomap.dashboard.conversation_history import HistoryStore,new_id

    before=ask(None,MODEL_COMPARISON_JOINT)
    faster=ask(before,'같은 운영안에서 어떤 예보 방법이 가장 빠른지 비교해줘')
    assert faster['result'],faster['clarification']
    old=faster['result'];comparison=old['document']['policy_replay']['comparison']
    assert comparison['view']=='runtime' and '1건 중앙 추론시간' in old['summary']
    revised=ask(faster,'같은 운영안에서 어떤 예보가 정확한지 비교해줘')
    assert revised['result'],revised['clarification']
    assert revised['result']['document']['policy_replay']['comparison']['view']=='accuracy'
    store=HistoryStore();owner,thread=new_id(),new_id()
    store.save(owner,thread,revised,{},revised['messages'])
    archived=next(item for item in store.analyses(owner) if item['revision']==faster['revision'])
    restored=store.load(owner,archived['id'],analysis=True)['state']
    edited=ask(restored,'총예산 3억원으로 바꿔줘')
    assert edited['result'],edited['clarification']
    assert edited['result']['document']['policy_replay']['comparison']['view']=='runtime'


def test_comparison_keeps_equal_values_and_never_ranks_missing_metrics_as_zero():
    from clicomap.reporting.forecast_replay_comparison import _rank

    cases=[dict(model=name,served=served,other_days=other,spent_krw=spending) for name,served,other,spending in
           [('a',5,2,40),('b',5,2,40),('c',4,2,40),('d',6,5,20),('legacy',6,0,20)]]
    methods={row['model']:dict(event_score={'interval_score':10},timing={'single_median_ms':5}) for row in cases}
    methods['legacy']['timing']=None
    _rank(cases,methods)
    assert [row['standing'] for row in cases]==['front','front','dominated','front','incomplete']


def test_single_action_comparison_keeps_daily_details_in_downloads():
    question=('울산 남구 2026년 1월부터 4월까지 보관 예측으로 PM2.5 35µg/m³ 초과 때만 '
              '차량 운행제한을 시행하면 대응 일정을 비교해줘. 하루 지연, 예측 상한 기준, '
              '예산 5억원, 일당 2천만원. '+MODEL_COMPARISON_REQUEST)
    s=ask(None,question)
    assert s['result'],s['clarification']
    result=s['result'];replay=result['document']['policy_replay']
    assert replay['request']['action']=='traffic' and len(replay['comparison']['groups'])==1
    bundle=exports(result)
    assert '같은 운영안의 예보 비교' in bundle['html'] and '날짜별 대응·예산' not in bundle['html']
    assert len(bundle['csv'].splitlines())==481 and len(json.loads(bundle['json'])['document']['policy_replay']['daily'])==480


def test_results_offer_one_click_comparison_and_select_the_paired_view(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from clicomap.dashboard import conversation_workspace as ui
    from clicomap.dashboard.forecast_replay_comparison import _mobile_table
    from clicomap.reporting.forecast_replay_comparison import comparison_rows
    from portfolio_support import resources

    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=90).run()
    app.chat_input(key='cw_message').set_value(MODEL_COMPARISON_JOINT).run()
    next(button for button in app.button if button.label=='예보 방법 비교').click().run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    assert '예보 비교' in {tab.label for tab in app.tabs}
    assert any({'기준일 대응','가정 집행액(원)','기준일 구간점수','1건 추론(ms)'}<=set(table.value.columns) for table in app.dataframe)
    assert any('같은 120일' in caption.value and '총예산 500,000,000원' in caption.value for caption in app.caption)
    comparison=app.session_state['cw_state']['result']['document']['policy_replay']['comparison']
    rows=comparison_rows(comparison,comparison['groups'][0],'decision')
    compact=_mobile_table(rows,'decision')
    assert '가정 집행액 (백만원)' in compact and '구간점수 / 추론(ms)' in compact
    assert all(row['기준일 대응'] in compact and row['1건 추론(ms)'] in compact for row in rows)

from copy import deepcopy

import pytest

from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.conversation_state import calculation_source
from clicomap.assistant.short_comparison import INDUSTRY,VEHICLE
from clicomap.reporting.calculation_record import build
from test_pair_assessment_calendar import EXPOSURE,accepted,scenario
from test_pair_effect_review import CALENDAR,COSTS,OPEN,ROAD,ask


FOCUS='PM2.5 직접 배출량을 기준으로 바꿔줘.'
RETURN='그 조건을 기존 계획에 반영해서 PM2.5 직접 배출량과 사업비를 다시 계산해줘.'


@pytest.fixture
def case(scenario):
    _,resources=scenario
    resources['capss']['pm25_tpy']=365.
    original=ask(resources,OPEN+CALENDAR+'예산 2천만원으로 NOx 배출량을 비교해줘. '+ROAD+'사업장 NOx 15%. '+COSTS)
    assert original['result']
    return original,resources


def verify(original,answer,value):
    assert not answer['clarification']
    result=validate_result(answer['result'])
    before,doc=original['result']['document'],result['document']
    assert doc['primary_pollutant']=='PM2.5' and doc['request']['decision_species']==['PM2.5']
    assert doc['request']['budget_million']==before['request']['budget_million']==20
    assert doc['baseline']==before['baseline']
    assert {row['id']:row['active_dates'] for row in doc['request']['candidates']}=={
        row['id']:row['active_dates'] for row in before['request']['candidates']}
    for row,old in zip(doc['candidates'],before['candidates'],strict=True):
        assert row['id']==old['id'] and row['reductions']['NOx']==old['reductions']['NOx']
        assert row['gross_cost_million']==old['gross_cost_million']
        assert row['net_present_cost_million']==old['net_present_cost_million']
    expected={VEHICLE:1.,INDUSTRY:6*value/100}
    for row in doc['candidates']:
        assert row['reductions']['PM2.5']==pytest.approx(expected[row['id']])
    return result


def test_change_only_the_comparison_pollutant_after_a_result(case,accepted):
    original,resources=case
    frozen=deepcopy(original['result'])
    asked=ask(resources,FOCUS,original,llm=True)
    assert not asked['result'] and asked['pending_recheck']['keys']==['industrial_pm25_pct']
    done=ask(resources,'10%로요.',asked,llm=True)
    verify(original,done,10)
    assert done['interpreter']=='compatible_llm'
    assert original['result']==frozen and any(row['result']==frozen for row in done['history'])
    proof={row['key']:row for row in calculation_source(done)['confirmed_inputs']}
    assert proof['primary_pollutant']['quote']==FOCUS
    assert proof['industrial_pm25_pct']['value']==10


def test_exposure_review_returns_to_new_pollutant_and_can_continue_editing(case,accepted):
    original,resources=case
    exposure=ask(resources,EXPOSURE,original)
    assert exposure['route']=='regional_iam'
    pending=ask(resources,RETURN,exposure,llm=True)
    assert pending['result']==exposure['result']
    assert pending['fields']['assessment_return_pending']['effect_keys']==['industrial_pm25_pct']
    completed=ask(resources,'10%로요.',pending,llm=True)
    doc=verify(original,completed,10)
    proof={row['key']:row for row in calculation_source(completed)['confirmed_inputs']}
    assert proof['primary_pollutant']['value']=='PM2.5'
    assert '10%' in proof['industrial_pm25_pct']['quote']
    inputs,steps,outputs=build(doc)
    expected='사업장 가동조정 PM2.5'
    assert any(row.label==expected and '적용 10%' in row.expression for row in inputs[:8])
    assert any(row.label==expected and '× 10 ÷ 100' in row.expression for row in steps[:8])
    assert any(row.label==expected and row.expression=='0.6 t' for row in outputs[:8])
    changed=ask(resources,'사업장 PM2.5 감축률은 12%로 바꿔줘.',completed,llm=True)
    verify(original,changed,12)


@pytest.mark.parametrize('reply',['사업장 PM2.5 순감축률은 10%입니다.','사업장 PM2.5 10%로 가정해줘.'])
def test_scope_and_candidate_rate_in_one_return_do_not_drop_the_other_policy(case,accepted,reply):
    original,resources=case
    exposure=ask(resources,EXPOSURE,original)
    done=ask(resources,RETURN+' '+reply,exposure,llm=True)
    verify(original,done,10)
    proof={row['key']:row for row in calculation_source(done)['confirmed_inputs']}
    assert proof['assessment_return_outcome']['value']=='배출·비용'
    assert proof['industrial_pm25_pct']['value']==10
    assert proof['primary_pollutant']['value']=='PM2.5'


def test_return_changes_to_explicit_joint_pollutants_with_existing_rates(case,accepted):
    original,resources=case
    exposure=ask(resources,EXPOSURE,original)
    pending=ask(resources,'기존 계획에서 NOx와 PM2.5를 모두 비교해서 사업비와 배출량을 다시 계산해줘.',exposure,llm=True)
    assert pending['fields']['assessment_return_pending']['effect_keys']==['industrial_pm25_pct']
    done=ask(resources,'사업장 PM2.5 10%',pending,llm=True)
    assert not done['clarification']
    doc=validate_result(done['result'])['document']
    assert set(doc['request']['decision_species'])=={'PM2.5','NOx'}
    assert len(doc['candidates'])==2


def test_bare_policy_reply_binds_the_already_supplied_rate(case,accepted):
    original,resources=case
    exposure=ask(resources,EXPOSURE,original)
    first=RETURN+' PM2.5 10%를 적용해줘.'
    pending=ask(resources,first,exposure,llm=True)
    assert '어디에 적용' in pending['clarification']['prompt']
    assert pending['fields']['assessment_return_pending']['effect_owner_rows'][0]['value']==10
    done=ask(resources,'사업장만요.',pending,llm=True)
    verify(original,done,10)
    proof={row['key']:row for row in calculation_source(done)['confirmed_inputs']}
    assert proof['industrial_pm25_pct']['scope_quote']=='사업장만요.'
    assert proof['industrial_pm25_pct']['quote']==first


def test_return_can_retry_effect_confirmation_without_changing_the_review(case,accepted,monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.grounded_reply import PROVIDER_RETRY_ACTION

    original,resources=case
    exposure=ask(resources,EXPOSURE,original)
    pending=ask(resources,RETURN,exposure,llm=True)
    confirm=provider.request_json

    def timeout(*args,**kwargs):
        raise provider.ProviderError('timeout')

    monkeypatch.setattr(provider,'request_json',timeout)
    rejected=ask(resources,'10%로요.',pending,llm=True)
    assert rejected['interpreter']=='llm_rejected'
    assert rejected['result']==exposure['result']
    monkeypatch.setattr(provider,'request_json',confirm)
    done=ask(resources,PROVIDER_RETRY_ACTION,rejected,llm=True)
    verify(original,done,10)
    proof={row['key']:row for row in calculation_source(done)['confirmed_inputs']}
    assert '10%' in proof['industrial_pm25_pct']['quote']


def test_explicit_switch_can_narrow_a_joint_display_without_erasing_rates(case,accepted):
    original,resources=case
    both=ask(resources,'PM2.5와 NOx를 모두 비교해줘. 사업장 PM2.5 10%.',original,llm=True)
    assert validate_result(both['result'])['document']['request']['decision_species']==['PM2.5','NOx']
    focus=ask(resources,FOCUS,both,llm=True)
    verify(original,focus,10)
    assert 'joint_review_species' not in focus['fields']

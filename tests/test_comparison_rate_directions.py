import pytest

from clicomap.assistant.conversation_state import calculation_source
from clicomap.assistant.short_comparison import INDUSTRY, VEHICLE
from clicomap.dashboard.conversation_history import HistoryStore, new_id
from clicomap.reporting.emission_review import columns, scope_for
from test_comparison_confirmation_queue import fail_calculation, unresolved
from test_comparison_focus_return import case
from test_pair_assessment_calendar import accepted, scenario
from test_saved_emissions_lookup import ask, saved


@pytest.mark.parametrize('wording',[
    'NOx 12%를 사업장에 적용하지 말고 차량에 적용해 줘.',
    'NOx 12%는 사업장에 반영하지 말고 차량에만요.',
    'NOx 12%는 사업장에는 적용하지 말고 차량에도 적용해 줘.',
    'NOx 12%를 사업장에 적용하지 말고 차량에만 적용한 뒤 차량 총지출을 보여줘.',
])
def test_declined_policy_is_not_applied_or_removed_from_the_roster(saved,wording):
    before,resources=saved
    after=ask(resources,wording,before,llm=True)
    assert after['result'] and after['interpreter']=='compatible_llm' and not after['clarification']
    assert after['fields']['vehicle_nox_pct']==12 and after['fields']['industrial_nox_pct']==15
    assert not after['fields'].get('excluded_policies')
    facts={row['key']:row for row in calculation_source(after)['confirmed_inputs']}
    assert facts['vehicle_nox_pct']['quote'] in wording
    assert 'industrial_nox_pct' not in facts or facts['industrial_nox_pct']['value']==15
    if '총지출' in wording:
        projection=scope_for(after,after['result'])
        assert projection['change_trace']['species']==['NOx']
        assert projection['change_trace']['ids']==[VEHICLE]
        _,equations,outputs=columns(after['result'],projection)
        assert any('365 × (5/365) × 12 ÷ 100' in item.expression for item in equations)
        assert {item.expression for item in outputs}=={'600 만원','0.6 t'}


def test_declining_one_pollutant_does_not_protect_a_following_different_edit(saved):
    before,resources=saved
    after=ask(resources,'NOx 12%는 사업장에 적용하지 말고 PM2.5 8%는 사업장에 적용해 줘.',before,llm=True)
    assert after['result'] and after['interpreter']=='compatible_llm'
    assert after['fields']['industrial_nox_pct']==15 and after['fields']['industrial_pm25_pct']==8
    assert 'vehicle_nox_pct' not in after['fields']


def test_expanding_an_exclusive_rate_adds_the_second_policy(saved):
    before,resources=saved
    after=ask(resources,'NOx 12%를 사업장에만 적용하지 말고 차량에도 적용해 줘.',before,llm=True)
    assert after['result'] and after['interpreter']=='compatible_llm'
    assert (after['fields']['industrial_nox_pct'],after['fields']['vehicle_nox_pct'])==(12,12)


def test_a_statement_to_keep_a_rate_does_not_replace_the_saved_value(saved):
    before,resources=saved
    after=ask(resources,'사업장 NOx 20%는 그대로 유지하고 차량 PM2.5 8%로 바꿔줘.',before,llm=True)
    assert after['result'] and after['interpreter']=='compatible_llm'
    assert (after['fields']['industrial_nox_pct'],after['fields']['vehicle_pm25_pct'])==(15,8)
    assert '사업장 가동조정 NOx는 기존 15%' in after['messages'][-1]['content']


def test_a_withdrawal_and_a_lookup_keep_the_original_sealed_result(saved,monkeypatch):
    before,resources=saved
    monkeypatch.setattr('clicomap.planning.integrated_policy.assess',fail_calculation)
    after=ask(resources,'NOx 12%는 사업장에 적용하지 말고 차량 총지출을 보여줘.',before,llm=True)
    assert after['result']==before['result'] and after['fields']==before['fields']
    assert after['result_revision']==before['revision'] and after['interpreter']=='compatible_llm'
    assert scope_for(after,after['result'])['financials']==['gross']


def test_excluded_pending_scope_stays_excluded_after_restore_and_another_edit(saved,monkeypatch,tmp_path):
    before,resources=saved
    with monkeypatch.context() as context:
        context.setattr('clicomap.planning.integrated_policy.assess',fail_calculation)
        pending=ask(resources,'NOx 12%로 바꿔줘.',before,llm=True)
        narrowed=ask(resources,'NOx 12%는 사업장에 적용하지 마.',pending,llm=True)
        assert unresolved(narrowed)=={'nox_pct'} and narrowed['clarification']['choices']==['차량 운행제한']
        store=HistoryStore(tmp_path/'pending-rates.sqlite')
        owner,thread=new_id(),new_id()
        store.save(owner,thread,narrowed,{},narrowed['messages'])
        saved_state=store.load(owner,thread)['state']
        budget=ask(resources,'예산은 1천만원으로 바꿔줘.',saved_state,llm=True)
        assert budget['clarification']['choices']==['차량 운행제한'] and budget['fields']['budget_million']==10
    after=ask(resources,'차량에 적용해 주세요.',budget,llm=True)
    assert after['result'] and after['fields']['vehicle_nox_pct']==12 and after['fields']['industrial_nox_pct']==15
    facts={row['key']:row for row in calculation_source(after)['confirmed_inputs']}
    assert 'NOx 12%는 사업장에 적용하지 마' in facts['vehicle_nox_pct']['context_quotes']


def test_discarding_all_pending_rates_restores_the_sealed_result(saved,monkeypatch):
    before,resources=saved
    monkeypatch.setattr('clicomap.planning.integrated_policy.assess',fail_calculation)
    pending=ask(resources,'NOx 12% 또는 14%로 검토해줘.',before,llm=True)
    after=ask(resources,'NOx 12% 또는 14% 둘 다 적용하지 마.',pending,llm=True)
    assert after['fields']==before['fields'] and after['result']==before['result']
    assert not after.get('pending_recheck') and after['result_revision']==before['revision']

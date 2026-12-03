import pytest

from clicomap.assistant.comparison_checks import open_checks
from clicomap.assistant.conversation_state import calculation_source
from clicomap.assistant.structured_retry import checklist,to_question
from clicomap.dashboard.conversation_history import HistoryStore,new_id
from clicomap.reporting.emission_review import columns,scope_for
from test_comparison_confirmation_queue import fail_calculation,unresolved
from test_comparison_focus_return import case
from test_pair_assessment_calendar import accepted,scenario
from test_saved_emissions_lookup import ask,saved


@pytest.mark.parametrize('wording',[
    'NOx 12%가 아니라 14%로 바꿔줘.',
    'NOx 감축률을 12%에서 14%로 바꾸고 차량 총지출을 보여줘.',
    'NOx 감축률 12% 대신 14%로 바꿔줘.',
])
def test_replacement_preserves_the_new_rate_until_its_policy_is_known(saved,monkeypatch,wording):
    before,resources=saved
    with monkeypatch.context() as context:
        context.setattr('clicomap.planning.integrated_policy.assess',fail_calculation)
        held=ask(resources,wording,before,llm=True)
    check,=open_checks(held['pending_recheck'])
    assert not held['result'] and check['context']['rates']=={'nox_pct':14}
    final=ask(resources,'사업장에 적용해 주세요.',held,llm=True)
    assert final['result'] and final['interpreter']=='compatible_llm'
    assert final['fields']['industrial_nox_pct']==14 and 'vehicle_nox_pct' not in final['fields']
    facts={row['key']:row for row in calculation_source(final)['confirmed_inputs']}
    assert all(span in wording for span in facts['industrial_nox_pct']['context_quotes'])
    assert facts['industrial_nox_pct']['value']==14


def test_rate_options_and_independent_edit_survive_save_before_scope_selection(saved,monkeypatch,tmp_path):
    before,resources=saved
    initial='NOx 12% 또는 14%를 검토하고 차량 PM2.5는 8%로 바꾸고 차량 총지출을 보여줘.'
    with monkeypatch.context() as context:
        context.setattr('clicomap.planning.integrated_policy.assess',fail_calculation)
        held=ask(resources,initial,before,llm=True)
        assert not held['result'] and held['clarification']['choices']==['12%','14%']
        assert 'nox_pct' not in held['fields'] and held['fields']['industrial_nox_pct']==15
        picked=ask(resources,'두 번째로요.',held,llm=True)
        assert not picked['result'] and unresolved(picked)=={'nox_pct'}
        assert '14%' in picked['clarification']['prompt']
    store=HistoryStore(tmp_path/'rates.sqlite')
    owner,thread=new_id(),new_id()
    store.save(owner,thread,picked,{},picked['messages'])
    final=ask(resources,'사업장에 적용해 주세요.',store.load(owner,thread)['state'],llm=True)
    assert final['result'] and final['interpreter']=='compatible_llm'
    scope=scope_for(final,final['result'])
    assert scope and scope['financials']==['gross']
    _,equations,outputs=columns(final['result'],scope)
    assert any('1,095 × (2/365) × 14 ÷ 100' in row.expression for row in equations)
    assert any(row.expression=='0.84 t' for row in outputs)
    facts={row['key']:row for row in calculation_source(final)['confirmed_inputs']}
    assert facts['industrial_nox_pct']['context_quotes']==['NOx 12% 또는 14%를 검토하고','두 번째로요.']
    assert final['fields']['vehicle_pm25_pct']==8


def test_options_for_a_known_policy_only_ask_for_value_and_offer_a_form(saved):
    before,resources=saved
    held=ask(resources,'사업장 NOx 12%, 사업장 NOx 14% 중에서 검토해줘.',before,llm=True)
    assert not held['result'] and unresolved(held)=={'industrial_nox_pct'}
    rows=checklist(held,resources['regions'])
    assert any(field.key=='comparison_rate_value_industrial_nox_pct' and status=='재확인 필요' for field,_,status in rows)
    packet=to_question(rows,{'comparison_rate_value_industrial_nox_pct':'14%'})
    final=ask(resources,packet,held,llm=True)
    assert final['result'] and final['interpreter']=='compatible_llm'
    assert final['fields']['industrial_nox_pct']==14 and 'policy' not in final['fields']


def test_both_policies_can_resolve_options_for_the_same_pollutant_in_the_form(saved):
    before,resources=saved
    held=ask(resources,'차량 NOx 10 또는 11%, 사업장 NOx 12%나 14% 중에서 검토해줘.',before,llm=True)
    assert not held['result'] and unresolved(held)=={'industrial_nox_pct','vehicle_nox_pct'}
    assert held['clarification']['choices']==['10%','11%']
    rows=checklist(held,resources['regions'])
    packet=to_question(rows,{'comparison_rate_value_vehicle_nox_pct':'11%','comparison_rate_value_industrial_nox_pct':'14%'})
    final=ask(resources,packet,held,llm=True)
    assert final['result'] and final['interpreter']=='compatible_llm' and not final['clarification']
    assert (final['fields']['industrial_nox_pct'],final['fields']['vehicle_nox_pct'])==(14,11)


@pytest.mark.parametrize('wording',[
    'NOx 감축률 12% 사업장 운영비는 일당 40만원으로 바꿔줘.',
    '사업장 운영비는 일당 40만원이고 NOx 감축률 12%로 바꿔줘.',
])
def test_cost_label_does_not_supply_the_policy_for_an_adjacent_rate(saved,monkeypatch,wording):
    before,resources=saved
    with monkeypatch.context() as context:
        context.setattr('clicomap.planning.integrated_policy.assess',fail_calculation)
        held=ask(resources,wording,before,llm=True)
    assert held['fields']['industrial_operating']==.4 and not held['result']
    assert held['fields']['industrial_nox_pct']==15 and 'industrial_reduction_pct' not in held['fields']
    assert unresolved(held)=={'nox_pct'}
    final=ask(resources,'차량에 적용해 주세요.',held,llm=True)
    assert final['result'] and final['interpreter']=='compatible_llm'
    assert final['fields']['vehicle_nox_pct']==12 and final['fields']['industrial_nox_pct']==15

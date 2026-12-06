from math import isclose

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.grounded_reply import applied_ai_inputs
from clicomap.reporting.calculation_record import build as record
from clicomap.reporting.model_implementation import method_for


QUESTION = '울산 울주군에서 공장 가동률이 60%에서 90%로 회복되면 작년에 설치한 방지시설 효과가 유지되나요?'
EFFICIENCY = 'PM10으로 보고 기준 제거율은 80%입니다.'
ASSUMPTION = '같은 기간으로 비교합니다. 무처리 배출량이 가동률에 비례한다고 가정합니다.'
RESOURCES = {'regions':[dict(code='31710',name='울산광역시 울주군'),dict(code='29200',name='광주광역시 광산구')]}


def ask(question, state=None, **options):
    return respond(state,question,RESOURCES,today='2026-11-21',**options)


def compare():
    state = ask(QUESTION)
    state = ask(EFFICIENCY,state)
    return ask('85%예요.',state)


def work(state):
    return state['result']['document']['work']


def test_revising_conflicting_values_retires_the_old_choices():
    first = compare()
    conflict = ask('변경 제거율 92%와 96%가 적혀 있어요.',first)
    assert conflict['clarification']['choices'] == ['변경 제거율 92%', '변경 제거율 96%']
    resolved = ask('뒤에 쓴 값으로 적용해 주세요.',conflict)
    assert resolved['fields']['eff_after'] == 96
    replaced = ask('변경 제거율 91% 또는 93% 혹은 97%라고 적혀 있어요.',conflict)
    assert replaced['clarification']['choices'] == []
    assert ask('두 번째요.',replaced)['result'] == first['result']


def test_load_change_partial_result_then_independent_efficiency_and_emission():
    first = ask(QUESTION)
    result = first['result']
    assert method_for(result)=='industrial_load'
    assert first['pending_recheck']['keys']==['species']
    assert [row['value'] for row in result['metrics']]==[30,1.5]
    assert '60% → 90%' in record(result)[0][0].expression
    state = compare()
    assert work(state)['efficiency_pp']==5 and 'outlet_ratio' not in work(state)
    assert state['pending_recheck']['keys']==['same_period']
    state = ask(ASSUMPTION,state)
    assert work(state)['outlet_ratio']==1.125
    assert work(state)['outlet_threshold']==pytest.approx(86.66666667)
    assert work(state)['removed_ratio']==1.59375
    assert '무처리 배출이 가동률에 비례한다고 가정' in state['result']['summary']
    state = ask('기준 무처리 배출량은 연간 1,000kg입니다.',state)
    assert work(state)['mass1']==1500 and work(state)['outlet0']==200 and work(state)['outlet1']==225
    validate_result(state['result'])
    inputs,equations,outputs = record(state['result'])
    assert any('1,500 × (100 − 85)' in row.expression for row in equations)
    assert any('200 → 225kg' in row.expression for row in outputs)
    assert any('1,000kg (입력) → 1,500kg (1,000 × 1.5)' in row.expression for row in inputs)
    assert any('800 → 1,275kg' in row.expression for row in outputs)
    assert any('비례' in row.expression for row in inputs)


def test_entered_masses_take_precedence_and_load_edit_requires_new_performance():
    prior = ask(ASSUMPTION,compare())
    entered = ask('기준 무처리 배출량은 연간 1톤, 변경 무처리 배출량은 1100kg/년입니다.',prior)
    assert work(entered)['mass_basis']=='entered' and work(entered)['outlet1']==165
    assert 'proportional' not in entered['fields']
    edited = ask('변경 가동률 95%로 올려주세요.',entered)
    assert edited['fields']['load_before']==60 and edited['fields']['eff_before']==80
    assert {'eff_after','mass_after','mass_after_period'}.isdisjoint(edited['fields'])
    assert 'outlet_ratio' not in work(edited) and edited['pending_recheck']['keys']==['eff_after']
    switched = ask('NOx로 봐주세요.',entered)
    assert switched['fields']['load_before']==60 and 'mass_before' not in switched['fields']
    assert switched['pending_recheck']['keys']==['eff_before','eff_after']


def test_incompatible_periods_and_rate_units_stay_unapplied():
    old = compare()
    mismatch = ask('기준 무처리 배출량은 연간 1톤, 변경 무처리 배출량은 월간 1100kg입니다.',old)
    assert 'outlet1' not in work(mismatch) and '연간과 월간' in mismatch['clarification']['prompt']
    assert ask('같은 기간으로 비교합니다.',mismatch)['pending_recheck']['keys']==['mass_before','mass_after']
    invalid = ask('기준 무처리 배출량은 10kg/h입니다.',old)
    assert invalid['result'] == old['result'] and invalid['fields']==old['fields']
    assert invalid['pending_recheck']['keys']==['mass_before']
    invalid = ask('변경 제거율을 5% 낮춰 주세요.',old)
    assert invalid['result'] == old['result'] and invalid['fields']==old['fields']
    unconfirmed = ask('같은 기간입니다. 무처리 배출량이 가동률에 비례한다고 가정하지 않습니다.',old)
    assert unconfirmed['fields']['proportional'] is False and 'outlet_ratio' not in work(unconfirmed)


def test_repeat_normalized_mass_keeps_its_period_and_actual_change_requires_period():
    state = ask('기준 무처리 배출량은 연간 1톤, 변경 무처리 배출량은 1100kg/년입니다.',compare())
    repeated = ask('변경 무처리 배출량 1.1톤입니다.',state)
    assert repeated['fields']==state['fields'] and work(repeated)['outlet1']==165
    revised = ask('변경 무처리 배출량 1200kg입니다.',repeated)
    assert 'mass_after_period' not in revised['fields'] and 'outlet1' not in work(revised)
    assert revised['fields']['mass_before_period']==state['fields']['mass_before_period']
    assert revised['pending_recheck']['keys']==['same_period']
    confirmed = ask('변경 무처리 배출량은 연간 1200kg입니다.',revised)
    assert work(confirmed)['outlet1']==180


def test_zero_old_emissions_reports_mass_without_an_undefined_ratio():
    state = ask('기준 제거율 100%, 변경 제거율 99%입니다.',compare())
    state = ask('기준 무처리 배출량 연간 1000kg, 변경 무처리 배출량 연간 1000kg.',state)
    assert work(state)['outlet_ratio'] is None and isclose(work(state)['outlet1'],10)
    assert work(state)['outlet0']==0 and work(state)['outlet_threshold']==100
    assert any(row.expression=='0 → 10kg' for row in record(state['result'])[2])
    zero_inlet = ask('기준 무처리 배출량 0kg입니다.',ask(ASSUMPTION,compare()))
    assert work(zero_inlet)['outlet0']==work(zero_inlet)['outlet1']==0
    assert 'outlet_ratio' not in work(zero_inlet) and 'outlet_threshold' not in work(zero_inlet)


def test_groq_only_accepts_grounded_fields_and_does_not_replace_on_failure(monkeypatch):
    def confirmation(_,payload,schema,**options):
        assert [(row['key'],row['value']) for row in payload['source_inputs'] if row['key'].startswith('load_')]==[
            ('load_before',60),('load_after',90)]
        assert all(row['quote'] in QUESTION for row in payload['source_inputs'])
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',confirmation)
    first = ask(QUESTION,use_llm=True,config=object())
    assert applied_ai_inputs(first)==3
    monkeypatch.setattr(provider,'request_json',lambda *args,**kwargs:{'input_ids':[]})
    failed = ask('변경 가동률을 75%로 해주세요.',first,use_llm=True,config=object())
    assert failed['extraction']['interpreter']=='llm_rejected'
    assert failed['fields']==first['fields']

from copy import deepcopy

import pytest

from clicomap.assistant.conversation_state import calculation_source
from clicomap.assistant.short_comparison import INDUSTRY, VEHICLE
from clicomap.reporting.emission_review import columns,scope_for
from test_comparison_confirmation_queue import fail_calculation,unresolved
from test_comparison_focus_return import case
from test_pair_assessment_calendar import accepted,scenario
from test_saved_emissions_lookup import ask,saved


@pytest.mark.parametrize(('wording','expected'),[
    ('사업장 NOx 12%는 어디서 나온 값이야?',['비율 15%','질문에 적은 값(12%)','CAPSS 2023년 공표값']),
    ('사업장 NOx 감축률 15%가 현장 관측값인지 보여줘.',['비율 15%','이 시나리오에 입력한 감축 가정']),
    ('사업장 일당 운영비 40만원이 어디서 나온 건지 알려줘.',['사용자 비용 입력','30 만원/일','질문에 적은 값(40만원)']),
    ('사업장 NOx 15%와 차량 운행제한 운영비 20만원의 출처를 각각 보여줘.',['비율 15%','차량 운행제한 · 운영비','20 만원/일']),
    ('차량 NOx 12%를 적용한다는 가정은 현실적으로 가능한지 검토해줘.',['비율 20%','현장 적용 가능성','시행 실적']),
    ('사업장 NOx 12%를 검토만 하고 실제 계산에는 반영하지 마. 차량 총지출을 보여줘.',['비율 15%','차량 운행제한 · 총지출','600 만원']),
])
def test_basis_queries_never_recalculate_or_apply_the_numbers(saved,monkeypatch,wording,expected):
    before,resources=saved
    monkeypatch.setattr('clicomap.planning.integrated_policy.assess',fail_calculation)
    after=ask(resources,wording,before,llm=True)
    assert after['result']==before['result'] and after['fields']==before['fields']
    assert after['interpreter']=='compatible_llm' and after['extraction']['read_only'] and not after['extraction']['applied_fields']
    assert after['result_revision']==before['revision']
    assert all(phrase in after['messages'][-1]['content'] for phrase in expected)


def test_mixed_basis_query_and_explicit_change_have_separate_projections(saved):
    before,resources=saved
    wording='사업장 NOx 12%는 어디서 나왔는지 확인하고 차량 PM2.5 8%로 바꿔줘.'
    after=ask(resources,wording,before,llm=True)
    assert after['result'] and after['interpreter']=='compatible_llm'
    assert after['fields']['industrial_nox_pct']==15 and after['fields']['vehicle_pm25_pct']==8
    assert '**변경 전 기록의 입력 근거**' in after['messages'][-1]['content']
    assert '직접 배출 적용 비율 15%' in after['messages'][-1]['content']
    scope=scope_for(after,after['result'])
    assert scope['ids']==[INDUSTRY] and scope['change_trace']['ids']==[VEHICLE]
    actual,calculation,outputs=columns(after['result'],scope)
    assert any('적용 8%' in row.expression for row in actual)
    assert any('365 × (5/365) × 8 ÷ 100' in row.expression for row in calculation)
    assert any(row.expression=='0.4 t' for row in outputs)
    facts={row['key']:row for row in calculation_source(after)['confirmed_inputs']}
    assert facts['vehicle_pm25_pct']['quote']=='차량 PM2.5 8%로 바꿔줘'


def test_source_connective_does_not_turn_a_quoted_cost_into_a_change(saved):
    before,resources=saved
    after=ask(resources,'사업장 일당 운영비 40만원은 어디에서 가져왔고 차량 PM2.5 8%로 바꿔줘.',before,llm=True)
    assert after['result'] and after['interpreter']=='compatible_llm'
    assert after['fields']['industrial_operating']==.3 and after['fields']['vehicle_pm25_pct']==8
    note=after['messages'][-1]['content']
    assert '**변경 전 기록의 입력 근거**' in note and '30 만원/일' in note and '질문에 적은 값(40만원)' in note


@pytest.mark.parametrize(('wording','field','value','old_text','output'),[
    ('사업장 일당 운영비 30만원이 어디서 나온 건지 확인하고 40만원으로 바꿔줘.',
     'industrial_operating',.4,'30 만원/일','40 만원/일 · 기간 합계 80 만원'),
    ('사업장 NOx 15%의 근거를 확인하고 14%로 바꿔줘.',
     'industrial_nox_pct',14,'비율 15%','0.84 t'),
])
def test_a_bare_followup_uses_the_single_identified_input_and_keeps_old_provenance(saved,wording,field,value,old_text,output):
    before,resources=saved
    after=ask(resources,wording,before,llm=True)
    assert after['result'] and after['interpreter']=='compatible_llm' and not after['clarification']
    assert after['fields'][field]==value
    note=after['messages'][-1]['content']
    assert '**변경 전 기록의 입력 근거**' in note and old_text in note
    _,_,outputs=columns(after['result'],scope_for(after,after['result']))
    assert any(row.expression==output for row in outputs)
    facts={row['key']:row for row in calculation_source(after)['confirmed_inputs']}
    assert facts[field]['quote'] in wording and facts[field]['context_quotes'][0] in wording


def test_source_query_during_recheck_opens_the_previous_sealed_record(saved,monkeypatch):
    before,resources=saved
    monkeypatch.setattr('clicomap.planning.integrated_policy.assess',fail_calculation)
    pending=ask(resources,'NOx 12%로 바꿔줘.',before,llm=True)
    opened=ask(resources,'사업장 NOx 15%가 현장 관측값인지 알려줘.',pending,llm=True)
    assert not opened['result'] and unresolved(opened)=={'nox_pct'} and opened['fields']==pending['fields']
    assert opened['extraction']['saved_result_view']==dict(revision=before['revision'],seal=before['result']['seal'])
    assert opened['extraction']['read_only'] and '비율 15%' in opened['messages'][-1]['content']


def test_computed_total_cannot_be_overwritten_as_a_cost_input(saved,monkeypatch):
    before,resources=saved
    monkeypatch.setattr('clicomap.planning.integrated_policy.assess',fail_calculation)
    after=ask(resources,'차량 총지출 600만원의 근거를 확인하고 700만원으로 바꿔줘.',before,llm=True)
    assert after['clarification'] and ('비용 항목' in after['clarification']['prompt'])
    assert after['fields']['budget_million']==before['fields']['budget_million']


def test_declining_an_operating_cost_keeps_it_while_new_cost_is_applied(saved):
    before,resources=saved
    after=ask(resources,'사업장 일당 운영비 40만원은 반영하지 말고 차량 일당 운영비 30만원을 반영해 줘.',before,llm=True)
    assert after['result'] and after['interpreter']=='compatible_llm'
    assert (after['fields']['industrial_operating'],after['fields']['operating'])==(.3,.3)
    outcomes={row['id']:row for row in after['result']['document']['candidates']}
    assert outcomes[VEHICLE]['gross_cost_million']==6.5 and outcomes[INDUSTRY]['gross_cost_million']==4.6


def test_quote_reads_only_the_confirmed_input_of_the_requested_revision(saved,monkeypatch):
    before,resources=saved
    first='사업장 일당 운영비 65만원으로 바꿔줘.'
    second='사업장 일당 운영비 78만원으로 바꿔줘.'
    earlier=ask(resources,first,before,llm=True)
    latest=ask(resources,second,earlier,llm=True)
    assert [item['id'] for item in latest['result']['document']['candidates']]==[VEHICLE,INDUSTRY]
    assert latest['fields']['operating']==before['fields']['operating']
    monkeypatch.setattr('clicomap.planning.integrated_policy.assess',fail_calculation)
    past=ask(resources,f'계산 기록 #{earlier["revision"]} 사업장 운영비 원문을 인용해줘.',latest,llm=True)
    assert past['result']==latest['result'] and past['extraction']['read_only'] and past['interpreter']=='compatible_llm'
    assert past['extraction']['saved_result_view']['revision']==earlier['revision']
    text=past['messages'][-1]['content']
    assert first in text and second not in text and '65 만원/일' in text
    current=ask(resources,'현재 계산의 사업장 운영비를 내가 뭐라고 입력했지?',past,llm=True)
    assert current['result']==latest['result'] and current['extraction']['read_only']
    assert second in current['messages'][-1]['content'] and first not in current['messages'][-1]['content']


def test_quote_shows_the_confirmation_and_not_an_unrelated_policy(saved,monkeypatch):
    before,resources=saved
    planned=ask(resources,'사업장 NOx 12% 또는 14% 중 하나를 적용할게요.',before,llm=True)
    applied=ask(resources,'2번',planned,llm=True)
    assert applied['fields']['industrial_nox_pct']==14
    monkeypatch.setattr('clicomap.planning.integrated_policy.assess',fail_calculation)
    answer=ask(resources,'사업장 NOx에 입력한 문장을 그대로 보여줘.',applied,llm=True)
    assert answer['result']==applied['result'] and answer['extraction']['read_only']
    content=answer['messages'][-1]['content']
    assert '12% 또는 14%' in content and '확인 답변 “2번”' in content and '비율 14%' in content
    assert '차량 운행제한' not in content


def test_quote_refuses_unverified_text_but_shows_public_inventory(saved,monkeypatch):
    before,resources=saved
    altered=deepcopy(before)
    altered['calculation_input']['confirmed_inputs'][0]['quote']='실제 입력에 없던 문장'
    monkeypatch.setattr('clicomap.planning.integrated_policy.assess',fail_calculation)
    answer=ask(resources,'사업장 PM2.5 감축률 입력 원문을 인용해줘.',altered,llm=True)
    assert answer['result']==before['result'] and answer['extraction']['read_only']
    assert '인용 가능한 사용자 원문은 계산 기록에 저장되어 있지 않습니다' in answer['messages'][-1]['content']
    assert '실제 입력에 없던 문장' not in answer['messages'][-1]['content']
    public=ask(resources,'사업장 NOx 기준 배출량의 CAPSS 원문을 보여줘.',before,llm=True)
    assert public['result']==before['result'] and public['extraction']['read_only']
    note=public['messages'][-1]['content']
    assert 'CAPSS 2023년 · 1,095 t/년' in note and 'CAPSS 공개 배출량 통계' in note
    assert '입력 원문' not in note and '비율 15%' not in note


def test_quote_and_change_use_the_old_input_proof_and_new_result(saved):
    before,resources=saved
    quoted='사업장 PM2.5 10%를 적용해줘.'
    mixed=ask(resources,'사업장 PM2.5 입력 원문을 인용하고 차량 PM2.5 8%로 바꿔줘.',before,llm=True)
    assert mixed['result'] and mixed['fields']['vehicle_pm25_pct']==8 and mixed['fields']['industrial_pm25_pct']==10
    assert mixed['interpreter']=='compatible_llm'
    assert quoted in mixed['messages'][-1]['content']
    inputs,equations,outputs=columns(mixed['result'],scope_for(mixed,mixed['result']))
    assert any('적용 8%' in row.expression for row in inputs)
    assert any('365 × (5/365) × 8 ÷ 100' in row.expression for row in equations)
    assert any(row.expression=='0.4 t' for row in outputs)

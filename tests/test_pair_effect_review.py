import pandas as pd
import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import comparison,validate_result
from clicomap.assistant.conversation_state import calculation_source
from clicomap.assistant.provider import Connection
from clicomap.assistant.short_comparison import INDUSTRY,VEHICLE
from clicomap.reporting.calculation_record import build
from clicomap.scenarios.regional import POLICY_SECTORS
from test_pair_assessment_calendar import COSTS,OPEN,accepted,scenario


CALENDAR='차량은 평일만, 사업장은 주말만 시행. '
ROAD='차량 활동량 20% 감소. '
INDUSTRY_PM='사업장 PM2.5 순감축률 10%. '


@pytest.fixture
def material(scenario):
    _,resources=scenario
    return {**resources,'capss':resources['capss'].assign(pm25_tpy=365.)}


def ask(material,text,previous=None,*,llm=False):
    return respond(previous,text,material,today='2026-12-03',use_llm=llm,
                   config=Connection('','','') if llm else None)


@pytest.mark.parametrize('reply',['15%로요.','NOx 15%','사업장 활동량 15% 감소.'])
def test_only_the_comparable_pollutant_is_requested_and_kept_scoped(material,accepted,reply):
    prior=ask(material,OPEN+CALENDAR+'NOx 배출량을 비교해줘. '+ROAD+INDUSTRY_PM+COSTS,llm=True)
    assert not prior['result'] and prior['clarification']['prompt'].startswith('사업장 NOx의 순감축률')
    assert prior['pending_recheck']['keys']==['industrial_nox_pct']
    assert prior['fields']['industrial_pm25_pct']==10
    result=ask(material,reply,prior,llm=True)
    assert not result['clarification'] and result['interpreter']=='compatible_llm'
    doc=validate_result(result['result'])['document']
    expected={VEHICLE:(1.,1.),INDUSTRY:(.9,.6)}
    for row in doc['candidates']:
        assert (row['reductions']['NOx'],row['reductions']['PM2.5'])==pytest.approx(expected[row['id']])
    assert doc['request']['decision_species']==['NOx']
    assert doc['best_ids']==[VEHICLE]
    proof={row['key']:row for row in calculation_source(result)['confirmed_inputs']}
    assert proof['industrial_pm25_pct']['confirmed_turn']==prior['revision']
    assert proof.get('industrial_nox_pct',proof.get('industrial_activity_pct'))['value']==15


def test_two_missing_species_keep_the_candidate_and_do_not_guess_a_bare_number(material):
    initial=ask(material,OPEN+CALENDAR+'PM2.5와 NOx를 모두 비교해줘. '+ROAD+COSTS)
    assert '사업장' in initial['clarification']['prompt'] and 'PM2.5' in initial['clarification']['prompt']
    still=ask(material,'15%',initial)
    assert not still['result'] and '정책과 물질' in still['clarification']['prompt']
    answer=ask(material,'사업장 NOx 15%하고 PM2.5 10%.',initial)
    assert not answer['clarification']
    assert answer['fields']['industrial_nox_pct']==15 and answer['fields']['industrial_pm25_pct']==10
    assert 'pm25_pct' not in answer['fields']
    assert validate_result(answer['result'])


@pytest.mark.parametrize('known_rate',[False,True])
def test_missing_public_inventory_explains_the_gap_and_prevents_an_overall_pick(material,known_rate):
    mask=material['capss']['sector'].eq(POLICY_SECTORS['industrial_control'][0])
    material['capss'].loc[mask,'nox_tpy']=float('nan')
    question=OPEN+CALENDAR+'PM2.5와 NOx를 모두 비교해줘. '+ROAD+INDUSTRY_PM+COSTS
    if known_rate:
        question+=' 사업장 NOx 15%.'
    state=ask(material,question)
    assert not state['clarification']
    result=validate_result(state['result'])
    doc=result['document']
    industrial=next(row for row in doc['candidates'] if row['id']==INDUSTRY)
    assert industrial['reductions']['NOx'] is None and industrial['reductions']['PM2.5']==pytest.approx(.6)
    assert industrial['net_present_cost_million']==pytest.approx(4.56)
    assert industrial['status']=='unknown' and doc['best_ids']==[]
    assert '사업장 가동조정' in result['summary'] and '추천을 보류' in result['summary']
    inputs,equations,outputs=build(result)
    entries=[[row for row in column if row.label=='사업장 가동조정 NOx'][0] for column in (inputs,equations,outputs)]
    assert '기준 배출 재고 없음' in entries[0].expression and '대입 보류' in entries[1].expression
    assert '기준 배출 재고 없음' in entries[2].expression
    assert ('적용 감축률 15%' in entries[0].expression)==known_rate
    assert inputs.index(entries[0])<8
    ledger=next(row for row in result['rows'] if row['후보']=='사업장 가동조정' and row['물질']=='NOx')
    assert '기준 배출 재고 없음' in ledger['구분']


def test_known_budget_failure_keeps_the_remaining_eligible_candidate_recommendation(material):
    material['capss'].loc[material['capss']['sector'].eq(POLICY_SECTORS['industrial_control'][0]),'nox_tpy']=float('nan')
    question=OPEN+CALENDAR+'예산 600만원으로 NOx 배출량을 비교해줘. '+ROAD+INDUSTRY_PM+COSTS.replace('400만원','700만원')
    result=validate_result(ask(material,question)['result'])
    doc=result['document']
    assert doc['best_ids']==[VEHICLE]
    assert next(row for row in doc['candidates'] if row['id']==INDUSTRY)['budget_status']=='fail'


def test_entire_region_inventory_gap_keeps_cost_and_can_replay(material):
    material['capss']['sgg_code']='11110'
    state=ask(material,OPEN+CALENDAR+'NOx를 대표 기준으로 비교해줘. '+COSTS)
    assert not state['clarification']
    result=validate_result(state['result'])
    assert result['document']['baseline']==[]
    assert result['document']['best_ids']==[]
    assert '기준 배출 재고 없음' in result['summary']
    assert [row['net_present_cost_million'] for row in result['document']['candidates']]==pytest.approx([5.75,4.56])


def test_historical_comparison_with_partial_requested_species_replays_without_enabling_the_new_gate(material):
    state=ask(material,OPEN+CALENDAR+'NOx 배출량을 비교해줘. '+ROAD+INDUSTRY_PM+COSTS)
    legacy=comparison(state['fields'],material,state['question'],'2026-12-03',effect_review=False)
    assert 'decision_species' not in legacy['document']['request']
    assert legacy['document']['best_ids']==[VEHICLE]
    assert validate_result(legacy)==legacy

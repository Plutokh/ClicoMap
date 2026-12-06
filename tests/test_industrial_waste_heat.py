"""Verify common heat conservation, outage overlap, and contract boundaries."""

import json

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.planning.industrial_waste_heat import BACKUP, COMPATIBLE, SAME_METER
from clicomap.reporting.calculation_record import build
from clicomap.reporting.conversation import exports
from clicomap.reporting.industrial_waste_heat import summary_columns
from clicomap.reporting.model_implementation import FORMULA_READINGS, METHODS, method_for


REGIONS=[{'code':'46230','name':'전라남도 광양시'},{'code':'46150','name':'전라남도 순천시'}]
INTRO='전남 광양시입니다. 제철 공정의 폐열과 공단 산업보일러의 천연가스 사용을 비교합니다. '
RECOVERY=INTRO+'폐열 회수율 50%와 70%를 적용하면 LNG 절감과 NOx는 얼마나 차이 나나요?'
SHARED='두 사용처가 같은 증기 배관에 연결돼 있어요.'
OUTAGE='폐열 공급이 연 600시간 중단되면 백업 보일러 때문에 효과가 얼마나 줄어요?'
LEDGER='열사용 계약서의 예상 열량과 계량기 실적을 어떻게 대조하나요?'
ALLOC='사용처가 둘일 때 폐열 절감 효과를 중복 계상하지 않으려면 어떻게 해야 해요?'
LOAD=('회수 전 가용 폐열 출력 10MW, 공통 증기 배관 열손실률 10%, 수요가 있는 평가시간 4,000시간, '
      '사용처 A의 유효 열부하 4MW, 사용처 B의 유효 열부하 3MW.')
FUEL=('사용처 A의 LNG 보일러 효율 80%, 사용처 B의 LNG 보일러 효율 90%, '
      '사용처 A의 LNG NOx 계수 0.2g/kWh, 사용처 B의 LNG NOx 계수 100g/MWh.')
CHOICE_A='사용처 A에 우선 공급'
CHOICE_PROP='동시 수요량 비율로 배분'
METERS=('계약서 예상 총 인도열 20,000MWh, 사용처 A의 계량 인도열 11,000MWh, 사용처 B의 계량 인도열 6,500MWh, '
        '공통 배관 사용처 인도 경계의 계량 열량 18,000MWh.')


def ask(*messages,state=None,**options):
    for text in messages:
        state=respond(state,text,{'regions':REGIONS},today='2026-12-02',**options)
        assert state['route']=='industrial_waste_heat'
        if state.get('result'):
            validate_result(json.loads(json.dumps(state['result'],ensure_ascii=False)))
    return state


def work(state):
    return state['result']['document']['work']


def test_recovery_counts_one_heat_pool_and_applies_different_boiler_factors():
    start=ask(RECOVERY,SHARED,LOAD,COMPATIBLE,BACKUP,FUEL)
    assert start['pending_recheck']['keys']==['policy']
    assert work(start)['base']['heat']==18000 and work(start)['alt']['heat']==pytest.approx(25200)
    assert 'fuel_saved' not in work(start)['alt']
    ready=ask(CHOICE_A,state=start)
    base,alt=(work(ready)[name] for name in ('base','alt'))
    assert [row['potential'] for row in base['sites']]==[4,.5]
    assert [row['potential'] for row in alt['sites']]==pytest.approx([4,2.3])
    assert base['fuel_saved']==pytest.approx(22222.222222) and alt['fuel_saved']==pytest.approx(30222.222222)
    assert work(ready)['changes']['fuel_saved']==pytest.approx(8000)
    assert work(ready)['changes']['nox_saved']==pytest.approx(800)
    assert 'posco_report_2016.pdf' in exports(ready['result'])['html']
    model=method_for(ready['result'])
    assert len(METHODS[model].stages)==len(FORMULA_READINGS[model])==3
    applied,formulas,outputs=summary_columns(ready['result'],build(ready['result']))
    assert [row.label for row in applied]==[row.label for row in formulas]==[row.label for row in outputs]
    assert outputs[0].expression=='8,000 MWh' and outputs[1].expression=='800 kg'

    saturated=ask('회수 전 가용 폐열 출력을 20MW로 바꾸면요?',state=ready)
    assert work(saturated)['base']['potential']==work(saturated)['alt']['potential']==7
    assert work(saturated)['changes']['fuel_saved']==work(saturated)['changes']['nox_saved']==0


def test_outage_does_not_use_all_600_hours_without_overlap():
    from clicomap.dashboard.policy_workbench import context_facts

    ready=ask(RECOVERY,SHARED,LOAD,COMPATIBLE,BACKUP,FUEL,CHOICE_A)
    scope=ask(OUTAGE,'전체 평가기간 시간 8,760시간.',state=ready)
    assert work(scope)['bounds']==[0,600]
    assert 'additional_fuel' not in work(scope)['alt_outage']
    assert work(scope)['alt_outage']['lost_heat_high']==pytest.approx(3780)
    assert scope['pending_recheck']['keys']==['overlap']
    assert '0–600시간' in scope['result']['summary']
    answer=to_question(checklist(scope,REGIONS),{'overlap':300})
    fixed=ask(answer,state=scope)
    assert fixed['fields']['window_hours']==8760 and 'window' not in fixed['fields']
    facts=dict(context_facts(fixed,REGIONS))
    assert facts['전체 평가시간']=='8,760시간' and facts['수요와 중단의 겹침']=='300시간'
    alt=work(fixed)['alt_outage']
    assert alt['lost_heat']==pytest.approx(1890)
    assert alt['additional_fuel']==pytest.approx(2266.6666667) and alt['additional_nox']==pytest.approx(376.6666667)
    revised=ask('전체 폐열 공급 중단시간을 650시간으로 늘려줘.',state=fixed)
    assert 'overlap' not in revised['fields'] and work(revised)['bounds']==[0,650]
    refused=ask('수요와 겹친 공급 중단시간 700시간.',state=fixed)
    assert refused['result']==fixed['result']
    assert '겹침 시간' in refused['clarification']['prompt']


def test_overlap_bound_is_tight_under_whole_window_and_zero_is_valid():
    ready=ask(RECOVERY,SHARED,LOAD,COMPATIBLE,BACKUP,FUEL,CHOICE_A)
    ranged=ask('폐열 공급 중단시간 600시간. 전체 평가기간 시간 4,500시간.',state=ready)
    assert work(ranged)['bounds']==[100,600]
    assert work(ranged)['alt_outage']['lost_heat_low']==pytest.approx(630)
    invalid=ask('수요와 겹친 공급 중단시간 0시간.',state=ranged)
    assert invalid['result']==ranged['result'] and '최소 겹침' in invalid['clarification']['prompt']
    changed=ask('전체 평가기간 시간 8,760시간. 수요와 겹친 공급 중단시간 0시간.',state=ranged)
    assert work(changed)['alt_outage']['additional_fuel']==0


def test_allocation_policy_changes_emissions_but_not_total_heat():
    original=ask(RECOVERY,SHARED,LOAD,COMPATIBLE,BACKUP,FUEL,CHOICE_A)
    changed=ask(ALLOC,CHOICE_PROP,state=original)
    assert changed['fields']['focus']=='allocation'
    case=work(changed)['alt']
    assert [row['potential'] for row in case['sites']]==pytest.approx([3.6,2.7])
    assert sum(row['potential'] for row in case['sites'])==pytest.approx(6.3)
    assert case['heat']==work(original)['alt']['heat']
    assert case['nox_saved']!=work(original)['alt']['nox_saved']
    separate=ask('각각 다른 증기 배관을 씁니다.',state=changed)
    assert 'base' not in work(separate) and 'shared' in separate['pending_recheck']['keys']
    rates=ask('기준 폐열 회수율 55%, 비교 폐열 회수율 75%.',state=changed)
    assert rates['fields']['focus']=='allocation'
    assert work(rates)['alt']['potential']==pytest.approx(6.75)


def test_contract_and_meter_comparison_never_adds_header_to_sites():
    base=ask(INTRO+LEDGER,'사용처 두 곳입니다.',METERS)
    assert 'actual' not in work(base)['ledger'] and base['pending_recheck']['keys']==['same_meter']
    aligned=ask(SAME_METER,state=base)
    ledger=work(aligned)['ledger']
    assert [ledger[key] for key in ('actual','contract_delta','attainment','meter_delta')]==[17500,-2500,87.5,500]
    _,formulas,outputs=summary_columns(aligned['result'],build(aligned['result']))
    assert formulas[0].expression=='17,500 − 20,000 = -2,500 MWh'
    assert outputs[2].expression=='17,500 MWh'
    corrected=ask('인도 지점이 달라요.',state=aligned)
    assert 'contract_delta' not in work(corrected)['ledger'] and corrected['fields']['meter_a']==11000
    conflict=ask('사용처 합산 계량 인도열 19,000MWh.',state=aligned)
    assert conflict['result']==aligned['result'] and '계량 합계가 다릅니다' in conflict['clarification']['prompt']


def test_groq_rejection_holds_prior_verified_results(monkeypatch):
    from clicomap.assistant import provider

    original=ask(RECOVERY,SHARED,LOAD,COMPATIBLE,BACKUP,FUEL,CHOICE_A)

    def confirm(_instruction,payload,_schema,**_kwargs):
        assert {'focus','stopped'}=={row['key'] for row in payload['source_inputs']}
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',confirm)
    grounded=ask(OUTAGE,state=original,use_llm=True,config=object())
    assert grounded['extraction']['interpreter']=='compatible_llm'
    monkeypatch.setattr(provider,'request_json',lambda *_a,**_kw:{'input_ids':[]})
    rejected=ask('수요와 겹친 공급 중단시간 300시간.',state=grounded,use_llm=True,config=object())
    assert rejected['extraction']['interpreter']=='llm_rejected'
    assert rejected['fields']==grounded['fields'] and rejected['result']==grounded['result']

"""Verify the cost, activity, and geographic accounting of external waste treatment."""

import json

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.planning.waste_diversion import MATCHED, PLAN_ALL, SAME_SERVICE
from clicomap.reporting.calculation_record import build
from clicomap.reporting.conversation import exports
from clicomap.reporting.model_implementation import FORMULA_READINGS, METHODS, method_for
from clicomap.reporting.waste_diversion import summary_columns


REGIONS = [{'code':'41131','name':'경기도 성남시 수정구'},
           {'code':'41135','name':'경기도 성남시 분당구'},
           {'code':'41171','name':'경기도 안양시 만안구'}]
INTRO = '경기 성남시입니다. 소각장 정기점검 기간에 관내 폐기물을 다른 지자체로 보내는 방안을 검토합니다. '
COST = INTRO+'보름간 외부 반출할 때 시설 운전비 절감과 외부 처리비를 함께 비교해주세요.'
RETURN = '빈 차로 돌아오는 거리도 계산에 포함해주세요.'
DISTANCE = '운반 거리가 한 차당 왕복 120km에서 180km로 늘면 어떤 항목을 다시 계산하죠?'
EVIDENCE = '반출 계약량과 처리장 계근량 중 실제 운반을 검증하는 자료는 어느 쪽인가요?'
EMISSION = '처리시설 밖으로 옮겨간 배출을 성남시 감축과 함께 표시해주세요.'
PLAN = '일일 계획 반출량 80톤/일. 차량 실적재 한도 18톤/회.'
ROAD = '적재 편도 거리 60km, 공차 복귀 거리 60km.'
RATE = '관내 회피 가능 운전단가 6만원/톤, 외부 처리 계약단가 10만원/톤, 운반 계약 거리단가 800원/km.'
LEDGER = '계약 예정량 1300톤, 반출 계근 순중량 1200톤, 반입 계근 순중량 1190톤, 외부 시설 실제 처리량 1180톤.'
FACTORS = ('NOx 기준. 관내 소각 배출계수 0.15kg/톤, 외부 처리 배출계수 100g/톤, '
           '왕복 공통 차량 배출계수 5g/km. 회당 관내 왕복 거리 20km.')
SEPARATE = '외부 처리비와 운반비 별도'
BUNDLED = '외부 위탁단가에 운반비 포함'


def ask(*texts,state=None,**options):
    for text in texts:
        state = respond(state,text,{'regions':REGIONS},today='2026-12-02',**options)
        assert state['route']=='waste_diversion'
        if state.get('result'):
            validate_result(json.loads(json.dumps(state['result'],ensure_ascii=False)))
    return state


def work(state):
    return state['result']['document']['work']


def test_planning_trips_cost_and_same_load_distance_change():
    current = ask(COST,RETURN,PLAN,PLAN_ALL,SAME_SERVICE,ROAD,RATE,SEPARATE)
    assert current['fields']['origin']=={'name':'경기도 성남시','whole':True}
    base = work(current)
    assert (base['plan'],base['daily_trips'],base['trips'],base['distance'])==(1200,5,75,9000)
    assert (base['avoided_cost'],base['treatment_cost'],base['haul_cost'],base['net_cost'])==(72e6,120e6,7.2e6,55.2e6)
    assert not current.get('pending_recheck')
    assert '공차 복귀가 포함' in current['result']['summary']
    changed = ask(DISTANCE,state=current)
    alternative = work(changed)
    assert (alternative['previous_distance'],alternative['distance'])==(9000,13500)
    assert (alternative['haul_cost_change'],alternative['net_cost'])==(3.6e6,58.8e6)
    assert alternative['trips']==75
    assert 'loaded' not in changed['fields'] and 'empty' not in changed['fields']
    result = current['result']
    inputs,equations,outputs = summary_columns(result,build(result))
    assert [row.label for row in inputs]==[row.label for row in equations]==[row.label for row in outputs]
    assert ('127,200,000 − 72,000,000 = 55,200,000 원', '55,200,000 원')==(equations[0].expression,outputs[0].expression)
    assert '판교 환경에너지시설' in exports(result)['html']
    method = method_for(result)
    assert len(METHODS[method].stages)==len(FORMULA_READINGS[method])==3


def test_weight_documents_are_compared_only_in_the_same_period_and_scope():
    reference = ask(INTRO+EVIDENCE)
    assert '발송지의 차량별 반출 계근표' in reference['result']['summary']
    assert reference['result']['document']['scope_pending']
    reported = ask(LEDGER,state=reference)
    assert 'route_gap' not in work(reported) and 'receipt_gap' not in work(reported)
    verified = ask(MATCHED,state=reported)
    assert [work(verified)[key] for key in ('dispatched_t','received_t','treated_t','route_gap','receipt_gap')]==[1200,1190,1180,-10,10]
    assert not verified['result']['document']['scope_pending']
    corrected = ask('두 계근 기록의 기간이 달라요.',state=verified)
    assert not corrected['fields']['matched'] and 'receipt_gap' not in work(corrected)
    assert 'route_gap' not in work(corrected) and work(corrected)['treated_t']==1180
    bad = ask('외부 실제 처리량 1195톤.',state=verified)
    assert bad['result']==verified['result']
    assert '반입량을 넘을 수 없습니다' in bad['clarification']['prompt']


def test_actual_cost_uses_confirmed_contract_billing_basis_and_local_mass():
    partial = ask(COST,LEDGER,MATCHED,SAME_SERVICE,ROAD,RATE,SEPARATE,'기간 실제 왕복 횟수 75회.')
    assert partial['pending_recheck']['keys']==['billing_basis']
    assert work(partial)['haul_cost']==7.2e6 and 'net_cost' not in work(partial)
    ready = ask('위탁비 정산은 반입 계근량으로 정산합니다.',state=partial)
    assert not ready.get('pending_recheck')
    assert [work(ready)[key] for key in ('treatment_cost','avoided_cost','net_cost')]==[119e6,70.8e6,55.4e6]
    revised = ask('외부 위탁비 정산은 최종 처리량 기준',state=ready)
    assert work(revised)['net_cost']==54.4e6
    revised = ask('관내 기준안은 다른 물량을 소각합니다.',state=revised)
    assert not revised['fields']['same_service'] and 'net_cost' not in work(revised)
    assert work(revised)['treatment_cost']==118e6


def test_emissions_boundaries_change_with_route_without_retaining_geographic_split():
    current = ask(INTRO+EMISSION,'기간 15일. 일일 계획 반출량 80톤. 차량 실적재 한도 18톤.',PLAN_ALL,SAME_SERVICE,ROAD,FACTORS)
    base = work(current)
    assert current['fields']['species']=='NOx' and current['fields']['foreign_ef']==.1
    assert [base[key] for key in ('avoided_emissions','destination_emissions','road_emissions')]==[180,120,45]
    assert [base[key] for key in ('local_net','outside_net','system_emissions')]==[-172.5,157.5,-15]
    changed = ask(DISTANCE,state=current)
    assert work(changed)['road_emissions_change']==22.5 and work(changed)['system_emissions']==7.5
    assert 'inside' not in changed['fields'] and 'local_net' not in work(changed)
    alt = ask('적재 NOx 배출계수 5g/km, 공차 NOx 배출계수 3g/km.',state=current)
    assert work(alt)['road_emissions']==36 and work(alt)['system_emissions']==-24
    assert 'local_net' not in work(alt)
    assert alt['pending_recheck']['keys']==['inside_loaded','inside_empty']
    local = ask('회당 관내 적재 거리 9km, 회당 관내 공차 거리 11km.',state=alt)
    assert work(local)['local_net']==pytest.approx(-174.15)
    assert work(local)['outside_net']==pytest.approx(150.15)
    assert '9 × 5 + 11 × 3' in ' '.join(row.expression for row in build(local['result'])[1])
    other = ask('CO₂',state=current)
    assert other['fields']['species']=='CO2' and 'road_emissions' not in work(other)


def test_bundled_rate_not_counted_twice_and_total_only_reports_trip_lower_bound():
    total = ask(COST,'기간 계획 반출량 1200톤. 차량 실적재 한도 18톤/회.',PLAN_ALL,SAME_SERVICE,ROAD,RATE,SEPARATE)
    assert work(total)['minimum_trips']==67 and 'net_cost' not in work(total)
    assert total['pending_recheck']['keys']==['trips']
    text = to_question(checklist(total,REGIONS),{'trips':75})
    assert work(ask(text,state=total))['haul_cost']==7.2e6
    bundled = ask(BUNDLED,state=total)
    assert work(bundled)['net_cost']==48e6 and 'haul_cost' not in work(bundled)
    assert not bundled.get('pending_recheck')
    multiple = ask('왕복 1회 운반단가 8만원/회, 톤당 운반단가 5천원/톤.',state=bundled)
    assert multiple['result']==bundled['result']
    assert '한 가지' in multiple['clarification']['prompt']


def test_provider_input_rejection_preserves_the_confirmed_ledger(monkeypatch):
    from clicomap.assistant import provider

    current = ask(COST,PLAN,PLAN_ALL,SAME_SERVICE,ROAD,RATE,SEPARATE)

    def answer(_instructions,payload,_schema,**_kwargs):
        assert {row['key'] for row in payload['source_inputs']}=={'focus','previous_round','round'}
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',answer)
    verified = ask(DISTANCE,state=current,use_llm=True,config=object())
    assert work(verified)['net_cost']==58.8e6 and verified['extraction']['interpreter']=='compatible_llm'
    monkeypatch.setattr(provider,'request_json',lambda *_a,**_k:{'input_ids':[]})
    rejected = ask('회당 왕복 거리 200km.',state=verified,use_llm=True,config=object())
    assert rejected['extraction']['interpreter']=='llm_rejected'
    assert rejected['result']==verified['result'] and rejected['fields']==verified['fields']

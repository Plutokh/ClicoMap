import json

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.calculation_record import build as record_for
from clicomap.reporting.model_implementation import method_for


REGIONS=[{'code':'11620','name':'서울특별시 관악구'}, {'code':'11650','name':'서울특별시 서초구'}]
OPEN='서울 관악구입니다. 단열 공사를 한 주택과 보일러만 교체한 주택을 따로 지원합니다. 세대당 한도 100만원에서 어느 조합이 같은 난방량을 적은 연료로 공급하나요?'
CITY='취약가구의 실제 집행비만 시비로 봐주세요.'
COMFORT='같은 실내온도로 비교해주세요.'
EQUAL='같은 유효열량으로 비교해주세요.'
THERMAL='기준 유효 난방열 10,000kWh, 단열 후 난방부하 감소율 20%, 기존 보일러 효율 80%, 교체 보일러 효율 90%.'
COST='단열만 세대당 실제 시비 85만원, 보일러만 세대당 실제 시비 60만원.'
JOINT='같은 세대 동시 시공을 포함하고, 동시 시공 세대당 실제 시비 120만원입니다.'
REBOUND='실내 온도를 평균 1도 높이는 반동이 생기면 연료 절감이 얼마나 줄어요?'
WEATHER='기상청 서울 108 일평균기온을 외기 대용으로 적용. 난방 기준온도 18℃.'
SEASON='반동 평가기간 2025-01-01~2025-01-31.'
MONITOR='공사 전후 도시가스량을 비교할 때 기온과 빈집 기간을 어떻게 맞추나요?'
OPEN_METER='서울 관악구입니다. 단열 공사를 한 주택과 보일러만 교체한 주택을 따로 지원합니다. '+MONITOR
WINDOWS='공사 전 검침기간 2024-01-01~2024-01-10, 공사 후 검침기간 2025-01-01~2025-01-10.'
VACANCY='공사 전 빈집 날짜 2024-01-02, 2024-01-03. 공사 후 빈집 날짜 2025-01-05.'
GAS='공사 전 거주일 난방 가스 1,000kWh, 공사 후 거주일 난방 가스 900kWh.'


def walk(*turns,state=None):
    for turn in turns:
        state=respond(state,turn,{'regions':REGIONS})
    return state


def result(state):
    return state['result']


def work(state):
    return result(state)['document']['work']


def test_joint_fuel_cost_requests_a_tariff_and_keeps_the_heat_inputs_on_edits():
    state=walk('보일러와 단열을 같이 해서 연료비가 얼마 절약되는지 계산해줘.',
               '서울 관악구입니다.',COMFORT,THERMAL)
    assert state['fields']['combined'] and '원/kWh' in state['clarification']['prompt']
    assert 'fuel_tariff' in {field.key for field,_,_ in checklist(state,REGIONS)}
    assert not any('연료비 절감' in row['label'] for row in result(state)['metrics'])
    unaligned=walk('난방 연료 변동단가 1200원/m³.',state=state)
    assert '발열량 기준' in unaligned['clarification']['prompt'] and 'fuel_tariff' not in unaligned['fields']
    state=walk('120원/kWh입니다.',state=state)
    assert not state['clarification']
    expected=(10_000/.8-8_000/.9)*120
    assert work(state)['arms']['joint']['fuel_cost_saving']==pytest.approx(expected)
    assert next(r for r in result(state)['metrics'] if r['label']=='동시 시공 난방 연료비 절감')['value']==pytest.approx(expected)
    assert any('× 120 = 433,333.333333 원' in row.expression for row in record_for(result(state))[1])
    state=walk('난방 연료 변동단가 150원/kWh.',state=state)
    assert state['fields']['heat']==10_000 and state['fields']['loss']==20
    assert work(state)['arms']['joint']['fuel_cost_saving']==pytest.approx(expected*1.25)


def test_annual_cost_scope_is_independent_of_notice_and_combined_physics():
    state=walk(OPEN,CITY)
    assert state['fields']['cap']==1_000_000
    assert state['fields']['actual_city'] is True
    assert '같은 유효열량' in state['clarification']['prompt']
    assert '세대별 시비에는 미적용' in result(state)['tables']['관악구 공고와 비용 범위'][1]['적용 범위']
    state=walk(COMFORT,THERMAL,state=state)
    assert work(state)['arms']['boiler']['city_paid'] is None
    assert '시비 한도 안에서 연료 투입량이 가장 낮은' not in result(state)['summary']
    state=walk(COST,JOINT,state=state)
    r=result(state)
    assert not state['clarification']
    assert work(state)['arms']['joint']['fuel']==pytest.approx(8000/.9)
    assert work(state)['arms']['joint']['eligible'] is False
    assert '시비 한도 안에서 연료 투입량이 가장 낮은 안은 단열만' in r['summary']
    assert '(10,000 × (1 − 20%)) ÷ 90%' in record_for(r)[1][2].expression
    assert method_for(r)=='home_retrofit'
    validate_result(json.loads(json.dumps(r)))
    state=walk(EQUAL,state=state)
    assert work(state)['arms']['insulation']['fuel']==pytest.approx(10000/.8)
    assert work(state)['arms']['joint']['fuel']==pytest.approx(10000/.9)
    assert 'loss' not in {field.key for field,_,_ in checklist(state,REGIONS)}


def test_thermostat_increase_uses_same_observed_days_and_changes_only_the_temperature():
    state=walk(OPEN,COMFORT,THERMAL,JOINT,REBOUND,SEASON,WEATHER)
    assert work(state)['rebound']['before']['hdd']==pytest.approx(571.3)
    assert work(state)['rebound']['after']['hdd']==pytest.approx(602.3)
    initial=work(state)['arms']['joint']['less_saving']
    assert initial==pytest.approx((8000/.9)*(602.3/571.3-1))
    state=walk('실내온도 상승 2도.',state=state)
    assert work(state)['rebound']['after']['hdd']==pytest.approx(633.3)
    assert work(state)['arms']['joint']['less_saving']==pytest.approx(2*initial)
    assert state['fields']['joint_city']==1200000


def test_actual_gas_is_normalized_by_occupied_day_hdd_and_rechecks_changed_dates():
    state=walk(OPEN_METER,WINDOWS,VACANCY,WEATHER,GAS)
    r=result(state)
    assert method_for(r)=='home_retrofit_normalize'
    assert work(state)['weather']['before']==dict(days=8,excluded=2,missing=0,hdd=144.3)
    assert work(state)['weather']['after']==dict(days=9,excluded=1,missing=0,hdd=182.1)
    assert work(state)['adjustment']['saved']==pytest.approx(1000/144.3*182.1-900)
    assert '1,000 ÷ 144.3 × 182.1 = 1,261.954262 kWh' in record_for(r)[1][1].expression
    assert not state['clarification']
    state=walk('공사 후 빈집 날짜 없음.',state=state)
    assert 'after_gas' not in state['fields'] and 'before_gas' in state['fields']
    assert work(state)['adjustment'] is None
    state=walk(to_question(checklist(state,REGIONS),{'after_gas':950}),state=state)
    assert work(state)['weather']['after']['days']==10 and state['fields']['after_gas']==950


def test_missing_or_incommensurate_meter_evidence_withholds_only_the_calculation():
    state=walk(OPEN,MONITOR,WINDOWS,VACANCY,WEATHER,GAS)
    state=walk('공사 후 거주일 난방 가스 85m³.',state=state)
    assert '같은 단위' in state['clarification']['prompt']
    assert state['fields']['after_gas']==900
    state=walk('공사 후 검침기간 2026-01-01~2026-01-10. 공사 후 빈집 날짜 없음. 공사 후 거주일 난방 가스 900kWh.',state=state)
    assert work(state)['weather']['after']['missing']==10 and work(state)['adjustment'] is None
    state=walk('공사 전 거주일 난방도일 150℃·일, 공사 후 거주일 난방도일 180℃·일.',state=state)
    assert work(state)['adjustment']['saved']==pytest.approx(300)


def test_certification_reference_requires_explicit_high_heating_value_and_is_replaceable():
    state=walk(OPEN,COMFORT,'기준 유효 난방열 10,000kWh, 단열 후 난방부하 감소율 20%, 기존 보일러 효율 80%.')
    rejected=walk('1종 인증 하한을 적용해주세요.',state=state)
    assert '고위발열량 기준인지' in rejected['clarification']['prompt']
    state=walk('고위발열량 기준입니다. 1종 인증 하한을 적용해주세요.',state=state)
    assert state['fields']['eta1_reference'] and state['fields']['new_eta']==92
    assert any('인증 하한' in row['basis'] for row in result(state)['inputs'])
    state=walk('교체 보일러 효율 89%.',state=state)
    assert state['fields']['new_eta']==89 and 'eta1_reference' not in state['fields']

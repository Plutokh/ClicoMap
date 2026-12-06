from copy import deepcopy

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.grounded_reply import applied_ai_inputs
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.calculation_record import build


RESOURCES = {'regions': [
    {'code':'31170','name':'울산광역시 동구'}, {'code':'28200','name':'인천광역시 남동구'},
    {'code':'41131','name':'경기도 성남시 수정구'}, {'code':'41135','name':'경기도 성남시 분당구'},
    {'code':'26440','name':'부산광역시 강서구'},
]}
SHORE = ('울산 동구입니다. 선박 보조엔진 평균 부하가 450kW이고 접속 부두에서 연 1,100시간 전기를 쓸 수 있습니다. '
         '보조엔진을 모두 끄고 육상전력을 쓰면 전기 사용량과 NOx를 얼마나 줄이나요?')
BERTH = '부산 강서구입니다. 접안 중 450kW로 1,200시간 전기를 쓰는 선박을 검토합니다. '
PARTICIPATION = '인천 남동구에서 사업장 10곳 중 3곳만 참여해도 목표를 달성하는지 최악·보통·최선으로 보고 싶어요.'
TRANSIT = ('경기 성남시입니다. 급행버스 증차와 환승 할인에 각각 예산을 쓸 수 있습니다. '
           '1년 9억원에서 어느 쪽이 승용차 통행을 많이 대체하는지 평가해주세요.')
TRIPS = ('증차안은 평일 출퇴근 1만 2천 건, 평일 그 외 4천 건, 주말 3천 건입니다. '
         '환승 할인은 평일 출퇴근 9천 건, 평일 그 외 5천 건, 주말 4천 건입니다.')


def ask(question, state=None, **kwargs):
    return respond(state, question, RESOURCES, today='2026-11-19', **kwargs)


def apply(state, values):
    return ask(to_question(checklist(state,RESOURCES['regions']),values),state)


def test_annual_treatment_counts_operating_days_once_and_keeps_policy_window_separate():
    question='가축 분뇨 처리량을 계산해줘. 하루 6톤을 연 250일 처리하면 연간 총량은 얼마야?'
    year=ask(question)
    assert 'days' not in year['fields'] and year['fields']['annual_operating_days']==250
    maintained=ask('반입이 없는 정비일은 250일 계산에 이미 빠져 있어요.',year)
    assert maintained['fields']['maintenance_excluded'] and maintained['result']['metrics'][0]['value']==1_500_000
    pending=ask('정책 시행기간은 30일이에요.',maintained)
    assert pending['result']['document']['values']['policy_kg'] is None
    assert '실제로 처리하는 날' in pending['clarification']['prompt']
    full=ask('그 기간 중 실제 가동일수는 22일입니다.',pending)
    assert full['fields']['policy_duration_days']==30 and full['fields']['annual_operating_days']==250
    validate_result(full['result'])
    assert full['result']['document']['values']=={'annual_kg':1_500_000,'policy_kg':132_000}
    assert any(row.expression=='6,000 × 22 = 132,000 kg' for row in build(full['result'])[1])


@pytest.mark.parametrize(('wording','annual_days','span','live_days'),[
    ('시범사업은 30일간이고 그중 실제로 가동할 날은 22일입니다.',250,30,22),
    ('정책 기간 가동일 22일, 정책 시행기간 30일, 연간 가동일 245일입니다.',245,30,22),
    ('올해 실제로 가동한 날은 240일이고, 정책은 32일 실시하며 그 기간에 실제 가동일은 23일입니다.',240,32,23),
])
def test_three_day_roles_are_preserved_across_word_order(monkeypatch,wording,annual_days,span,live_days):
    calls=[]
    def confirm(_instructions,payload,_schema,**_options):
        calls.append(payload)
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',confirm)
    base=ask('가축 분뇨 처리량을 계산해줘. 하루 6톤을 연 250일 처리하면 연간 총량은 얼마야?')
    full=ask(wording,base,use_llm=True,config=object())
    assert full['interpreter']=='compatible_llm' and not full['clarification'] and len(calls)==1
    roles={'annual_operating_days':annual_days,'policy_duration_days':span,'policy_operating_days':live_days}
    assert {key:full['fields'][key] for key in roles}==roles
    assert full['result']['document']['values']=={'annual_kg':6000*annual_days,'policy_kg':6000*live_days}
    assert all(value==roles[key] for key,value in full['extraction']['applied_fields'].items())
    assert all(row['quote'] in wording for row in calls[0]['source_inputs'])
    validate_result(full['result'])
    shorter=ask('정책 기간은 28일입니다.',full)
    assert shorter['fields']['policy_duration_days']==28 and shorter['fields']['annual_operating_days']==annual_days
    assert 'policy_operating_days' not in shorter['fields'] and shorter['result']['document']['values']['policy_kg'] is None
    assert '실제로 처리하는 날' in shorter['clarification']['prompt']


def test_shore_actual_hours_then_load_basis_then_emissions():
    first = ask(SHORE)
    assert not first['result']['metrics'] and '실제 접속 합계' in first['clarification']['prompt']
    assert first['fields']['possible_hours']==1100 and 'hours' not in first['fields']
    actual = ask('접속시간은 이미 실제 접속한 시간만 합친 거예요.',first)
    assert actual['fields']['hours']==1100 and '축출력' in actual['clarification']['prompt']
    electricity = apply(actual,{'load_basis':'electric'})
    assert electricity['result']['document']['results']=={'energy':495000}
    calculated = apply(electricity,{'ship_nox':10.0,'grid_nox':1.0})
    result=calculated['result']
    validate_result(result)
    assert result['document']['results']=={'energy':495000,'onsite':4950,'grid':495,'net':4455}
    inputs,equations,outputs=build(result)
    assert any('450 × 1,100' in row.expression for row in equations)
    assert any(row.expression=='4,455 kg' for row in outputs)
    assert any(row.label=='접속시간' for row in inputs)
    held = ask('일부 선박이 냉동화물 때문에 보조엔진을 20% 계속 돌리면 순감축은 얼마인가요?',calculated)
    assert not held['result']['metrics'] and '전체 선내 전기수요' in held['clarification']['prompt']
    assert apply(held,{'retained':20.0})['result']['document']['results']['net']==3564


def test_shore_demand_uses_stated_electric_load_before_supply_conditions():
    initial = ask(BERTH+'kW와 kWh를 구분해서 필요한 총 전력량을 알려주세요.')
    assert not initial['clarification'] and 'kW는 한 시점의 전력' in initial['messages'][-1]['content']
    assert initial['fields']['region_name']=='부산광역시 강서구'
    annual = ask('접속시간은 한 해 전체 합입니다.',initial)
    result = annual['result']
    validate_result(result)
    assert result['document']['results']=={'demand':540000}
    assert '한 해의 합계' in result['summary']
    inputs,equations,outputs = build(result)
    assert any(row.expression=='1,200시간 · 연간 합계' for row in inputs)
    assert equations[0].expression=='450 × 1,200 = 540,000 kWh'
    assert outputs[0].expression=='540,000 kWh'
    assert not any(spec.key=='retained' for spec,_,_ in checklist(annual,RESOURCES['regions']))
    assert apply(annual,{'hours':1000})['result']['document']['results']=={'demand':450000}
    unit = ask(BERTH+'전력의 kg/MWh 배출계수를 kWh 자료와 어떻게 맞추나요?')
    assert '1kg/MWh는 1g/kWh' in unit['messages'][-1]['content'] and not unit['clarification']
    load = ask(BERTH+'보조엔진을 평균 70% 부하로 운전했다면 대안 비교는 어떻게 바뀌어요?')
    assert load['fields']['engine_load_pct']==70 and load['result']['document']['results']=={'demand':540000}
    assert '육상전력을 접속하는 시간' in load['clarification']['prompt']


def test_shore_supply_uses_separate_connection_hours_converted_factors_and_both_boundaries():
    demand = ask(BERTH+'전력 수요와 선박·전력망 배출을 계산식에서 각각 보여주세요.')
    scope = ask('실제 접속시간은 900시간이고 보조엔진을 모두 끕니다.',demand)
    assert scope['fields']['hours']==1200 and scope['fields']['shore_hours']==900
    assert scope['result']['document']['results']=={'demand':540000,'energy':405000}
    assert '계수' in scope['clarification']['prompt']
    full = ask('보조엔진 전기 생산 기준 NOx 계수 8g/kWh, 소비단 전력 NOx 계수 1.5kg/MWh입니다.',scope)
    result = full['result']
    validate_result(result)
    assert not full['clarification']
    assert result['document']['results']=={'demand':540000,'energy':405000,'onsite':3240,'grid':607.5,'net':2632.5}
    inputs,equations,outputs = build(result)
    assert any(row.expression=='1.5 kg/MWh = 1.5 g/kWh' for row in inputs)
    assert equations[-1].expression=='3,240 − 607.5 = 2,632.5 kg'
    assert outputs[-1].expression=='2,632.5 kg'
    assert '이하여야' in ask('실제 접속시간은 1,300시간입니다.',full)['clarification']['prompt']
    edited = apply(full,{'grid_nox':1.0})
    assert 'grid_nox_source_unit' not in edited['fields'] and edited['result']['document']['results']['net']==2835
    new_load = ask('보조엔진을 평균 70% 부하로 운전합니다.',full)
    assert new_load['result']['document']['results']=={'demand':540000,'energy':405000,'grid':607.5}
    assert '보조엔진 전기 생산 기준 NOx 계수' in new_load['clarification']['prompt']
    keeps_engine = ask('보조엔진을 모두 끄지 않습니다.',full)
    assert 'retained' not in keeps_engine['fields'] and keeps_engine['result']['document']['results']=={'demand':540000}


def test_shore_public_reference_uses_named_plant_and_reports_loss_separately():
    from clicomap.assistant.shore_load_question import GRID_MENU
    from clicomap.reporting.conversation import exports

    demand = ask(BERTH+'전력 수요와 선박·전력망 NOx를 보여주세요.')
    scope = ask('실제 접속시간은 900시간이고 보조엔진을 모두 끕니다.',demand)
    partial = ask('보조엔진 전기 생산 기준 NOx 계수 8g/kWh입니다.',scope)
    assert GRID_MENU in partial['clarification']['choices']
    assert partial['result']['document']['results']['onsite']==3240
    assert 'net' not in partial['result']['document']['results']
    menu = ask(GRID_MENU,partial)
    assert menu['result']==partial['result']
    assert all('보령복합' not in choice and '서울복합' not in choice for choice in menu['clarification']['choices'])
    choice = next(choice for choice in menu['clarification']['choices'] if '신보령' in choice)
    selected = ask(choice,menu)
    result = selected['result']
    validate_result(result)
    data = result['document']
    ref = data['grid_reference']
    assert ref['plant']=='신보령' and ref['loss_pct']==3.52 and ref['loss_is_public']
    assert data['results']['grid']==pytest.approx(405*ref['generation_g_kwh']/.9648)
    assert data['results']['net']==pytest.approx(3240-data['results']['grid'])
    assert any(row.label=='소비단 NOx 환산' and '3.52/100' in row.expression for row in build(result)[1])
    assert all(source['url'].split('?')[0] in exports(result)['html'] for source in data['source_snapshot']['sources'])
    assert any(spec.key=='grid_nox' and value==ref['consumer_g_kwh'] and '공개 발전 실적 대용값' in basis
               for spec,value,basis in checklist(selected,RESOURCES['regions']))

    loss = ask('송배전 손실률은 5%로 바꿔줘.', selected)['result']['document']
    assert loss['grid_reference']['loss_pct']==5 and not loss['grid_reference']['loss_is_public']
    assert loss['results']['grid']==pytest.approx(405*ref['generation_g_kwh']/.95)
    direct = ask('소비단 전력 NOx 계수 1.5g/kWh로 변경해 주세요.',selected)
    assert 'grid_reference' not in direct['fields']
    assert direct['result']['document']['results']['net']==2632.5
    refused = ask('실측 자료로만 계산해줘.',selected)
    assert 'grid_reference' not in refused['fields'] and 'net' not in refused['result']['document']['results']
    assert '실측만 사용한다는 조건' in ask(choice,refused)['clarification']['prompt']
    assert ask(choice.replace('2025년','2024년'),partial)['result'] is None
    assert ask(choice.replace('신보령','보령복합'),partial)['result'] is None


def test_shore_fleet_total_and_per_ship_times_reconcile_without_double_counting():
    opening = ask('부산항에서 배 10척이 정박 중 육상전력을 쓰면 발전소 몫까지 포함해 질소산화물이 얼마나 줄어요?')
    assert opening['route']=='shore_load' and opening['fields']['fleet_count']==10
    time = ask('연간 1,500시간이 아니라 배 10척을 모두 합쳐 1,500시간이에요.',opening)
    assert time['fields']['hours']==1500 and time['fields']['hours_fleet_scope']=='total'
    assert '1,500시간' in time['clarification']['prompt'] and not time['result']
    demand = ask('척당 동일한 전기부하 400kW입니다.',time)
    assert demand['result']['document']['results']=={'demand':600000}
    scope = ask('실제 접속시간은 척당 90시간이고 보조엔진을 모두 끕니다.',demand)
    assert scope['result']['document']['connected_hours']==900
    scoped = ask('보조엔진 전기 생산 기준 NOx 계수 8g/kWh, 소비단 전력 NOx 계수 1.5kg/MWh입니다.',scope)
    result = scoped['result']
    validate_result(result)
    assert result['document']['results']=={'demand':600000,'energy':360000,'onsite':2880,'grid':540,'net':2340}
    per_vessel = ask('접안 시간은 척당 150시간입니다.',scoped)
    assert per_vessel['result']['document']['results']==result['document']['results']
    inputs, equations, outputs = build(per_vessel['result'])
    assert '10척 × 척당 150시간 = 1,500 선박·시간' in inputs[1].expression
    assert '10척 × 척당 90시간 = 900 선박·시간' in inputs[2].expression
    assert equations[-1].expression=='2,880 − 540 = 2,340 kg' and outputs[-1].expression=='2,340 kg'
    updated = apply(per_vessel,{'hours':200})
    assert updated['fields']['hours_fleet_scope']=='per_vessel' and updated['result']['document']['aggregate_hours']==2000


def test_shore_fleet_weighted_load_requires_the_load_of_the_connected_subset():
    first = ask('부산항에서 선박 10척이 접안 중 육상전력으로 바꾸는 NOx 효과를 봐주세요. 접안시간 합계 1,500시간.')
    demand = ask('접안시간 가중 평균 전기부하 400kW입니다.',first)
    scope = ask('실제 접속시간은 합계 900시간이고 보조엔진을 모두 끕니다.',demand)
    assert scope['result']['document']['results']=={'demand':600000}
    assert '접속하는 시간만 가중한 평균' in scope['clarification']['prompt']
    ready = ask('접속시간 가중 평균 전기부하 500kW입니다.',scope)
    assert ready['result']['document']['results']=={'demand':600000,'energy':450000}
    assert ready['fields']['load']==400 and ready['fields']['shore_load_kw']==500
    assert build(ready['result'])[1][-1].expression=='500 × 900 × (1−0/100) = 450,000 kWh'
    impossible = ask('접속시간 가중 평균 전기부하 1,000kW입니다.',scope)
    assert not impossible['result'] and '전력수요를 초과' in impossible['clarification']['prompt']


def test_participation_keeps_three_cases_and_enforces_same_pollutant_and_period():
    state=ask('보통은 6곳, 가장 좋으면 9곳이 참여합니다.',ask(PARTICIPATION))
    assert [state['fields'][key] for key in ('total','low','mid','high')]==[10,3,6,9]
    assert '연간 감축 목표' in state['clarification']['prompt']
    with pytest.raises(ValueError,match='물질'):
        apply(state,{'target':100.0})
    result=apply(state,{'species':'NOx','target':100.0,'per_site':20.0})['result']
    validate_result(result)
    assert [metric['value'] for metric in result['metrics']]==[60,120,180]
    assert [row['판정'] for row in result['tables']['참여 시나리오와 목표 판정']]==['미충족','충족','충족']
    assert all(build(result))
    corrupted=deepcopy(result)
    corrupted['metrics'][0]['value']=150
    with pytest.raises(ValueError):
        validate_result(corrupted)


def test_transit_time_split_keeps_whole_city_year_and_budget():
    state=ask('출퇴근과 주말 통행을 구분해주세요.',ask(TRANSIT))
    assert state['fields']=={'region_name':'경기도 성남시','years':1,'budget_krw':900_000_000,
                             'periods':['평일 출퇴근','평일 그 외','주말']}
    assert '승용차에서 전환한 통행 건수' in state['clarification']['prompt']
    updated=apply(state,{'years':2,'budget_krw':1_100_000_000})
    assert updated['fields']=={**state['fields'],'years':2,'budget_krw':1_100_000_000}


def test_transit_counts_recompute_and_keep_the_existing_scope_and_published_revision():
    state=ask('출퇴근과 주말 통행을 구분해주세요.',ask(TRANSIT))
    complete=ask(TRIPS,state)
    original=complete['result']
    validate_result(original)
    inputs,equations,outputs=build(original)
    assert any('1년 · 제시 예산 900,000,000원' in row.expression for row in inputs)
    assert [row.expression for row in equations]==['12,000 + 4,000 + 3,000 = 19,000 건',
                                                  '9,000 + 5,000 + 4,000 = 18,000 건',
                                                  '19,000 − 18,000 = 1,000 건']
    assert [row.expression for row in outputs]==['19,000 건','18,000 건','1,000 건']
    updated=apply(complete,{'trip_fare_weekend':5500})
    assert updated['result']['metrics'][-1]['value']==-500
    assert updated['history'][-1]['result']['seal']==original['seal']
    changed=ask('평가 기간은 2년입니다.',updated)
    assert not changed['result'] and not any(key.startswith('trip_') for key in changed['fields'])


def test_transit_batch_reuses_unchanged_counts_only_when_the_budget_comparison_confirms_it():
    initial = ask(TRIPS,ask('출퇴근과 주말 통행을 구분해주세요.',ask(TRANSIT)))
    edit = '예산을 11억 원으로 변경하고 환승 할인 주말은 두 배로 바꿔줘.'
    pending = ask(edit,initial)
    assert pending['fields']==initial['fields'] and pending['result']==initial['result']
    assert '새 예산에서도 그대로' in pending['clarification']['prompt']
    revised = ask('나머지 조건은 그대로 유지',pending)
    assert revised['fields']=={**initial['fields'],'budget_krw':1_100_000_000,'trip_fare_weekend':8_000}
    assert [row['value'] for row in revised['result']['metrics']]==[19_000,22_000,-3_000]
    assert ask(edit+' 나머지 조건은 그대로 유지해줘.',initial)['fields']==revised['fields']
    new_years = ask('평가 기간만 두 배로, 환승 할인 주말은 두 배로 바꿔줘. 나머지 조건은 그대로 유지해줘.',initial)
    assert new_years['result']==initial['result'] and new_years['fields']==initial['fields']
    assert '승용차에서 전환한 통행 건수' in new_years['clarification']['prompt']


def test_transit_budget_removal_keeps_period_and_other_trip_inputs():
    initial = ask(TRIPS,ask('출퇴근과 주말 통행을 구분해주세요.',ask(TRANSIT)))
    revised = ask('예산 조건만 빼고, 환승 할인 주말을 두 배로 비교해줘.',initial)
    fields = {**initial['fields'],'trip_fare_weekend':8_000}
    fields.pop('budget_krw')
    assert revised['fields']==fields
    assert [row['value'] for row in revised['result']['metrics']]==[19_000,22_000,-3_000]
    assert all(item['label']!='제시 예산' for item in revised['result']['inputs'])
    assert revised['history'][-1]['result']==initial['result']


def test_transit_needs_like_for_like_vehicle_counts_and_disjoint_bands():
    state=ask(TRANSIT)
    unsafe=ask('증차안은 승차 태그 1,000건, 환승 할인은 500건입니다.',state)
    assert not any(key.startswith('trip_') for key in unsafe['fields'])
    partial=ask('증차안 승용차 대체 차량통행 평일 1,200건입니다.',state)
    assert 'trip_bus_total' not in partial['fields']
    daily=ask('증차안 전체 승용차 대체 차량통행 하루 30건입니다.',state)
    assert '평가기간 전체' in daily['clarification']['prompt'] and not daily['result']
    mixed=ask('증차안 합계 800건, 평일 출퇴근 500건입니다.',state)
    assert '한 가지 범위' in mixed['clarification']['prompt']
    total=apply(state,{'trip_bus_total':0,'trip_fare_total':800})
    validate_result(total['result'])
    assert total['result']['document']['totals']=={'bus':0,'fare':800}
    changed=ask('출퇴근과 주말 통행을 구분해주세요.',total)
    assert 'trip_bus_total' not in changed['fields'] and not changed['result']


def test_transit_shift_keeps_prior_mode_share_and_requires_remaining_car_share():
    opening='버스 증차와 환승 할인 중 환승 할인 이용자의 절반이 이미 대중교통 이용자라면 감축 효과는요?'
    pending=ask('성남시',ask('평가 기간은 1년입니다.',ask(opening)))
    assert pending['fields']['shift_existing']==50
    assert pending['fields']['region_name']=='경기도 성남시'
    assert '나머지 중 승용차 전환 비중' in pending['clarification']['prompt']
    pending=apply(pending,{'shift_trips':20000,'shift_occupancy':1.5})
    provisional=pending['result']
    validate_result(provisional)
    assert '나머지 중 승용차 전환 비중' in pending['clarification']['prompt']
    assert provisional['document']['results']['share']==[0,100]
    assert provisional['document']['results']['displaced']==pytest.approx([0,6666.6666667])
    assert '0–6,666.66667건' in provisional['summary'] and '0–100%' in provisional['summary']
    assert '미입력' in build(provisional)[0][-1].expression
    narrowed=apply(pending,{'shift_car_share_range':'30~60%'})
    validate_result(narrowed['result'])
    assert narrowed['result']['document']['results']['displaced']==[2000,4000]
    assert '사용자 입력' in build(narrowed['result'])[0][-1].expression
    assert '10,000 × 30% ÷ 1.5 = 2,000 건' in [row.expression for row in build(narrowed['result'])[1]]
    assert 'shift_car_share' not in narrowed['fields']
    with pytest.raises(ValueError,match='하한'):
        apply(pending,{'shift_car_share_range':'80~40%'})
    with pytest.raises(ValueError,match='30~60%'):
        apply(pending,{'shift_car_share_range':'60%'})
    final=ask('60%예요.',narrowed)
    assert 'shift_car_share_range' not in final['fields']
    result=final['result']
    validate_result(result)
    inputs,equations,outputs=build(result)
    assert result['kind']=='transit_shift' and len(inputs)==5
    assert '10,000 × 60% ÷ 1.5 = 4,000 건' in [row.expression for row in equations]
    assert [row.expression for row in outputs]==['8,000 건','4,000 건','-4,000 건']
    changed=ask('기존 대중교통 비중은 25%로 바꿔주세요.',final)
    assert changed['result']['document']['results']['displaced']==6000
    assert changed['history'][-1]['result']['seal']==result['seal']
    longer=ask('평가 기간은 2년입니다.',changed)
    annual=ask('연간 이용 인통행 2만 건입니다.',longer)
    assert '전체 평가기간의 합계' in annual['clarification']['prompt'] and 'shift_trips' not in annual['fields']


def test_transit_exhaust_separates_sources_zero_distance_and_pollutant_change():
    prompt='교통수요 변화와 버스가 추가 배출한 양을 각각 보여주세요.'
    pending=ask(prompt,ask(TRANSIT))
    assert '평가할 물질' in pending['clarification']['prompt']
    bus=('증차안 줄어든 승용차 주행거리 80,000km, 추가 버스 주행거리 6,000km, '
         '승용차 배출계수 NOx 0.5g/km, 버스 배출계수 NOx 8g/km.')
    fare='환승 할인안 줄어든 승용차 주행거리 50,000km, 추가 버스 주행거리 0km, 승용차 배출계수 0.5g/km.'
    pending=ask(bus,pending)
    assert '환승 할인' in pending['clarification']['prompt'] and not pending['result']
    finished=ask(fare,pending)
    result=finished['result']
    validate_result(result)
    assert result['kind']=='transit_emission' and result['document']['results']['bus']['break_even']==5000
    assert [row['value'] for row in result['metrics']]==[40,48,-8,25,0,25]
    inputs,equations,outputs=build(result)
    assert len(inputs)==4 and len(outputs)==2
    assert [row.expression for row in equations]==['(80,000 × 0.5 − 6,000 × 8) ÷ 1,000 = -8 kg',
                                                   '(50,000 × 0.5 − 0) ÷ 1,000 = 25 kg']
    bad=ask('환승 할인안 승용차 배출계수 0.5g/km. PM2.5로 봐주세요.',finished)
    assert not bad['result'] and bad['fields']==finished['fields'] and '계수 앞' in bad['clarification']['prompt']
    changed=apply(finished,{'emission_species':'PM2.5'})
    assert not changed['result'] and changed['fields']['emission_bus_car_km']==80000
    assert not any(key.endswith('_factor') for key in changed['fields'])
    assert changed['history'][-1]['result']['seal']==result['seal']
    statuses={spec.key:status for spec,_,status in checklist(changed,RESOURCES['regions'])}
    assert statuses['emission_fare_bus_factor']=='선택 입력 · 주행 0km'
    assert statuses['emission_fare_car_factor']=='미입력'


def test_transit_exhaust_threshold_surfaces_without_inventing_added_distance():
    pending=ask('교통수요 변화와 버스가 추가 배출한 양을 각각 보여주세요.',ask(TRANSIT))
    pending=ask('증차안만 배출 계산. 줄어든 승용차 주행거리 8만km, 승용차 배출계수 NOx 0.5g/km, 버스 배출계수 NOx 8g/km.',pending)
    result=pending['result']
    validate_result(result)
    assert 'emission_bus_bus_km' not in pending['fields'] and pending['clarification']
    assert result['document']['evaluation']=='emission_threshold'
    assert [row['value'] for row in result['metrics']]==[40,5000]
    inputs,equations,outputs=build(result)
    assert '추가 거리 미입력' in inputs[-1].expression
    assert equations[0].expression=='(80,000 × 0.5) ÷ 8 = 5,000 km'
    assert outputs[0].expression=='회피 40 kg · 경계 5,000 km'
    computed=ask('6,000km예요.',pending)['result']
    assert computed['document']['results']['bus']['net']==-8


def test_schema_failure_holds_old_values_and_form_retries_without_model(monkeypatch):
    state=ask(PARTICIPATION)
    config=provider.connection('https://api.groq.com/openai/v1','openai/gpt-oss-120b','test-key')
    calls=[]

    def failed(instructions,payload,schema,**kwargs):
        calls.append(payload)
        return {'input_ids':['wrong']}

    monkeypatch.setattr(provider,'request_json',failed)
    held=ask('보통은 6곳, 가장 좋으면 9곳이 참여합니다.',state,use_llm=True,config=config)
    assert len(calls)==2 and held['fields']==state['fields'] and applied_ai_inputs(held)==0
    pending={spec.key:(value,status) for spec,value,status in checklist(held,RESOURCES['regions'])}
    assert pending['low']==(3,'사용자 입력') and pending['mid']==(None,'미입력')
    assert apply(held,{'mid':6,'high':9})['fields']['high']==9 and len(calls)==2


def test_retry_form_renders_values_and_submits_typed_scope():
    app=AppTest.from_string('''
import streamlit as st
from clicomap.dashboard.structured_retry import render
state={'route':'transit_demand','fields':{'years':1,'budget_krw':900000000},'revision':2,'clarification':{'prompt':'통행을 확인해 주세요'}}
render(state,[],lambda message:st.session_state.update(receipt=message))
''',default_timeout=20).run()
    assert not app.exception
    assert [item.value for item in app.number_input]==[1,900_000_000,None,None]
    app.number_input[0].set_value(2)
    next(button for button in app.button if button.label=='입력값 적용').click().run()
    assert app.session_state['receipt']=='평가 기간은 2년입니다'

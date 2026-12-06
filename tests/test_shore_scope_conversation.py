from copy import deepcopy

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.calculation_record import build


RESOURCES = {'regions':[{'code':'46130','name':'전라남도 여수시'},{'code':'26440','name':'부산광역시 강서구'},
                        {'code':'11500','name':'서울특별시 강서구'}]}
INTRO = '전남 여수시입니다. 선박 육상전력과 하역장비 전동화를 각각 예비 검토했습니다.'
SCOPE = f'{INTRO} 이번에는 정박 전력만 같은 접속률에서 보고 싶어요.'
TOTAL = '선박별 시간이 아니라 배 전체 합계 1,000시간으로 정정하면 어떤 입력이 바뀌나요?'
BERTH = '앞서 입력한 합계는 전체 접안시간입니다.'
LOAD = '척당 동일한 전기부하 400kW입니다.'
RATE = '접안시간 대비 접속률 60%를 적용하고 보조엔진을 모두 끕니다.'
PRICE = '전기 단가만 180원/kWh로 바뀐 경우 출처 표시에 어떻게 남기나요?'
HISTORY = '선택하지 않은 대안과 기존 기록을 다시 확인하고 싶어요.'


def ask(text, old=None, **options):
    return respond(old,text,RESOURCES,today='2026-11-21',**options)


def advance(*questions):
    state = None
    for question in questions:
        state = ask(question,state)
    return state


def test_two_connection_rates_use_a_common_denominator_and_existing_energy_balance():
    first=ask('부산 강서구입니다. 선사들이 비용 부담 때문에 육상전력 접속을 자주 포기합니다. '
              '접속률이 30%와 60%일 때 배출과 비용을 비교해주세요.')
    assert first['route']=='shore_load' and first['fields']['comparison_rates_pct']==[30,60]
    assert '전체 접안시간' in first['clarification']['prompt'] and '접안 횟수' in first['clarification']['prompt']
    second=ask('신청하지 않은 배는 보조엔진을 계속 썼습니다.',first)
    assert second['fields']['unconnected_engine'] and 'retained' not in second['fields']
    assert second['clarification']['prompt']==first['clarification']['prompt']
    third=ask('전체 접안시간 대비입니다. 접안시간은 200시간이고 평균 전기부하 100kW입니다.',second)
    assert third['fields']['comparison_rate_basis']=='time'
    assert third['fields']['hours']==200 and third['fields']['load']==100
    assert '접속 중 보조엔진' in third['clarification']['prompt']
    result=ask('접속 중에는 보조엔진을 모두 끕니다. 보조엔진 전기 생산 기준 NOx 계수 10g/kWh, '
               '소비단 NOx 계수 1g/kWh, 전기 단가 150원/kWh입니다.',third)['result']
    rows=result['tables']['접속률별 배출·전력량 요금']
    assert [(row['접속시간 (h)'],row['육상전력 사용량 (kWh)']) for row in rows]==[(60,6000),(120,12000)]
    assert [(row['NOx 순감축 (kg)'],row['전력량 요금 (원)']) for row in rows]==[(54,900000),(108,1800000)]
    assert '기본·수요·접속 요금' in str(result['limitations'])
    validate_result(result)
    _,equations,outputs=build(result)
    assert any(row.label.startswith('30%') and '6,000' in row.expression for row in equations)
    assert any(row.label.startswith('60%') and '108' in row.expression for row in outputs)


def test_call_share_is_retained_until_user_provides_time_based_alternatives():
    state=ask('부산 강서구의 육상전력 접안 횟수 기준 접속률 25%와 55%를 비교해주세요.')
    assert state['fields']['comparison_rate_basis']=='calls'
    assert state['fields']['comparison_rates_pct']==[25,55]
    assert '대안별 접속시간' in state['clarification']['prompt']
    assert not state['result']['metrics']
    new=ask('접안시간 대비 접속률 35%와 45%로 검토해줘.',state)
    assert new['fields']['comparison_rate_basis']=='time' and new['fields']['comparison_rates_pct']==[35,45]
    assert '평균 선내 전기부하' in new['clarification']['prompt']


def test_changing_tariff_on_a_pair_retains_the_two_rates():
    before=ask('여수시 선박 육상전력을 접안시간 대비 접속률 20%와 80%에서 요금 비교해줘. '
               '평균 전기부하 100kW, 정박시간은 100시간이며 보조엔진을 모두 끕니다. 전기 단가 100원/kWh.')
    assert before['result']['document']['rate_comparison']
    assert 'ship_nox' not in before['fields'] and before['clarification'] is None
    after=ask('전기 단가만 125원/kWh로 바꿔줘.',before)
    assert after['fields']['comparison_rates_pct']==[20,80]
    rows=after['result']['tables']['접속률별 배출·전력량 요금']
    assert [row['전력량 요금 (원)'] for row in rows]==[250000,1000000]
    assert all('NOx 순감축 (kg)' not in row for row in rows)


def test_resolving_ambiguous_district_does_not_drop_the_two_rates():
    original=ask('강서구의 육상전력 접안시간 대비 접속률 25%와 55%를 비교받고 싶어요.')
    assert original['fields']['comparison_rates_pct']==[25,55]
    assert original['fields']['comparison_region_issue']
    resolved=ask('부산 강서구요.',original)
    assert resolved['fields']['region_name']=='부산광역시 강서구'
    assert resolved['fields']['comparison_rates_pct']==[25,55]
    assert 'comparison_region_issue' not in resolved['fields']
    assert '평균 선내 전기부하' in resolved['clarification']['prompt']


def test_scope_is_separate_and_ambiguous_total_is_held_before_assignment():
    first = ask(SCOPE)
    assert first['fields']['berth_only'] and first['fields']['same_connection_rate']
    assert '접속률(%)' in first['clarification']['prompt']
    narrowed = ask('장비 전동화는 이번 평가에서 제외해주세요.',first)
    assert narrowed['fields']==first['fields']
    pending = ask(TOTAL,narrowed)
    assert pending['fields']['aggregate_hours_pending']==1000
    assert not {'hours','shore_hours'} & pending['fields'].keys()
    assert '전체 접안시간인가요, 실제 육상전력 접속시간인가요' in pending['clarification']['prompt']
    assert all(build(pending['result']))
    form = checklist(pending,RESOURCES['regions'])
    confirmed = ask(to_question(form,{'aggregate_time_role':'berth'}),pending)
    assert confirmed['fields']['hours']==1000 and confirmed['fields']['hours_fleet_scope']=='total'
    assert 'aggregate_hours_pending' not in confirmed['fields']
    assert '가중한 평균 전기부하' in confirmed['clarification']['prompt']
    other = ask('실제 육상전력 접속시간입니다.',pending)
    assert other['fields']['shore_hours']==1000 and 'hours' not in other['fields']
    assert other['fields']['connection_basis']=='actual'
    corrected = ask('실제 접속시간이 아니라 전체 접안시간입니다.',pending)
    assert corrected['fields']['hours']==1000 and 'shore_hours' not in corrected['fields']


def test_time_percentage_and_tariff_multiply_fleet_hours_once_and_keep_source():
    demand = advance(SCOPE,TOTAL,BERTH,LOAD)
    assert demand['result']['document']['results']=={'demand':400_000}
    assert 'fleet_count' not in demand['fields']
    charge = advance(SCOPE,TOTAL,BERTH,LOAD,RATE,PRICE)
    result = charge['result']
    validate_result(result)
    assert result['document']['results']=={'demand':400_000,'energy':240_000,'electricity_charge':43_200_000}
    assert charge['clarification'] is None
    source = next(row for row in result['inputs'] if row['label']=='육상전력 전력량 단가')
    assert source['basis']=='사용자 입력 · 고지서 미검증' and source['value']==180
    inputs,equations,outputs = build(result)
    assert any('1,000 선박·시간' in item.expression for item in inputs)
    assert any(row.expression=='1,000 × 60 ÷ 100 = 600 선박·시간' for row in equations)
    assert any(row.expression=='240,000 × 180 = 43,200,000 원' for row in equations)
    assert any(row.expression=='43,200,000 원' for row in outputs)
    updated = ask('전기 단가 180원/kWh가 아니라 200원/kWh입니다.',charge)
    assert updated['fields']=={**charge['fields'],'tariff_krw_kwh':200}
    assert updated['result']['document']['results']['electricity_charge']==48_000_000
    assert updated['history'][-1]['result']==result
    rejected = ask('접안 횟수 기준 접속률 50%로 바꿔 주세요.',charge)
    assert rejected['fields']==charge['fields'] and rejected['result']==charge['result']
    assert '시간 비율인지' in rejected['clarification']['prompt']


def test_tariff_without_energy_remains_a_documented_input_and_history_is_read_only():
    first = ask(f'{INTRO} {PRICE}')
    assert first['fields']['tariff_krw_kwh']==180
    assert not first['result']['document']['results'] and all(build(first['result']))
    saved = ask(f'{INTRO} {HISTORY}')
    assert saved['view_request']=='기록 비교' and saved['result'] is None
    current = advance(SCOPE,TOTAL,BERTH,LOAD,RATE,PRICE)
    before = deepcopy(current)
    answer = ask(HISTORY,current)
    assert answer['view_request']=='기록 비교' and answer['result_revision']==current['revision']
    assert answer['fields']==before['fields'] and answer['result']==before['result'] and current==before


def test_groq_role_confirmation_only_exposes_this_turn_and_rejects_a_price_on_failure(monkeypatch):
    captured = []

    def confirm(instructions,payload,schema,**options):
        captured.append(payload)
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',confirm)
    state = ask(f'{INTRO} {TOTAL}',use_llm=True,config=object())
    chosen = ask(BERTH,state,use_llm=True,config=object())
    assert chosen['extraction']['applied_fields']=={'aggregate_time_role':'berth'}
    assert len(captured[-1]['source_inputs'])==1
    assert '1,000' not in str(captured[-1]) and chosen['fields']['hours']==1000

    def fail(*args,**options):
        raise provider.ProviderError('timeout')

    monkeypatch.setattr(provider,'request_json',fail)
    rejected = ask(PRICE,chosen,use_llm=True,config=object())
    assert rejected['extraction']['interpreter']=='llm_rejected'
    assert rejected['fields']==chosen['fields'] and rejected['result']==chosen['result']

from copy import deepcopy

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist
from clicomap.reporting.compost_control import TITLES as COMPOST_PURPOSES

from test_alley_policy import WIND, WIND_CONFIRM, WIND_VALUES, REGIONS as ALLEY_REGIONS
from test_alley_policy import AMOUNTS as ALLEY_AMOUNTS, BUDGET as ALLEY_BUDGET, CAP as ALLEY_CAP, SAME as ALLEY_SAME
from test_boiler_rollout import STAGE, REGIONS as BOILER_REGIONS
from test_coating_oxidizer_conversation import EFFICIENCY, GROSS, OPENING, PHASE, RESOURCES as COATING_RESOURCES
from test_compost_control import COST, FINANCE, MASS, PERFORMANCE, REGIONS
from test_manure_storage import HYD, INTERVAL, NUMBERS, REGIONS as MANURE_REGIONS
from test_shore_availability_conversation import ELECTRIC, FACTORS, FULL, RESOURCES as SHORE_RESOURCES, USE_AVAILABLE


def send(state, text, resources=REGIONS, config=None):
    return respond(state,text,resources,use_llm=config is not None,config=config,today='2026-11-23')


def table(state, resources=REGIONS):
    return {spec.key:(value,status) for spec,value,status in checklist(state,resources['regions'])}


def configure(monkeypatch, *, bad_purpose=False, purpose='incidence'):
    calls = []

    def fake(instruction,payload,schema,**options):
        calls.append(payload)
        if 'supported_views' in payload:
            return dict(purpose=purpose,quote='다른 요청' if bad_purpose else payload['question'])
        assert all(item['quote'] in payload['question'] for item in payload['source_inputs'])
        return dict(input_ids=[item['id'] for item in payload['source_inputs']])

    monkeypatch.setattr(provider,'request_json',fake)
    return object(),calls


@pytest.mark.parametrize('resources,opening,wording,expected', [
    (COATING_RESOURCES, (OPENING, PHASE, GROSS),
     '65%는 신설 장치 VOC 포집률이고 85%는 산화효율입니다.',
     {'capture_pct':65,'destruction_pct':85}),
    (COATING_RESOURCES, (OPENING, PHASE, EFFICIENCY),
     '기존 도료 방지 전 VOC는 1,200kg/년이고 600kg/년은 전환 도료 방지 전 VOC예요.',
     {'base_generated_kg_y':1200,'coating_generated_kg_y':600}),
    ({'regions':BOILER_REGIONS}, (STAGE, '기준일 2025-12-31.'),
     '117가구가 실제 신청 가구이고 110가구가 적격 확인 가구이며 96가구가 실제 설치 완료 가구입니다.',
     {'applied':117,'eligible':110,'installed':96}),
    (SHORE_RESOURCES, (FULL, USE_AVAILABLE, ELECTRIC, FACTORS),
     '7g/kWh는 보조엔진 전기 생산 기준 NOx 계수이고 2g/kWh는 소비단 NOx 계수예요.',
     {'ship_nox':7,'grid_nox':2}),
])
def test_labeled_value_first_replies_reach_the_active_table(monkeypatch, resources, opening, wording, expected):
    config,calls = configure(monkeypatch)
    previous = None
    for turn in opening:
        previous = send(previous,turn,resources)
    state = send(previous,wording,resources,config)
    assert state['route']==previous['route']
    assert state['interpreter']=='compatible_llm'
    assert state['extraction']['applied_fields']==expected
    assert state['messages'][-2]['content']==wording
    assert len(calls)==1 and {item['key'] for item in calls[0]['source_inputs']}==expected.keys()
    assert all(table(state,resources)[key]==(value,'사용자 입력') for key,value in expected.items())
    assert not state.get('clarification')
    assert state['result']['metrics']
    validate_result(state['result'])


def test_shore_value_first_needs_electric_production_and_consumption_boundaries(monkeypatch):
    config,calls = configure(monkeypatch)
    state = None
    for turn in (FULL, USE_AVAILABLE, ELECTRIC, FACTORS):
        state = send(state,turn,SHORE_RESOURCES)
    out = send(state,'7g/kWh는 선박 NOx 계수이고 2g/kWh는 전력 공급 NOx 계수예요.',SHORE_RESOURCES,config)
    assert not calls
    assert out['fields']==state['fields'] and out['result']==state['result']
    assert '엔진 축출력 기준인가요' in out['clarification']['prompt']
    assert '발전단 기준인가요' in out['clarification']['prompt']


def test_shore_keeps_the_clear_factor_and_reuses_the_pending_number(monkeypatch):
    config,calls = configure(monkeypatch)
    state = None
    for turn in (FULL, USE_AVAILABLE, ELECTRIC, FACTORS):
        state = send(state,turn,SHORE_RESOURCES)
    wording = '7g/kWh는 선박 NOx 계수이고 2g/kWh는 소비단 NOx 계수예요.'
    held = send(state,wording,SHORE_RESOURCES,config)
    assert held['extraction']['applied_fields']=={'grid_nox':2}
    assert table(held,SHORE_RESOURCES)['grid_nox']==(2,'사용자 입력')
    assert table(held,SHORE_RESOURCES)['ship_nox'][1]=='재확인 필요'
    assert not held.get('result')
    assert held['clarification']['choices']==['선내 전기 생산량 기준']
    assert held['clarification']['reason']=='배출계수의 적용 기준을 확인합니다.'
    assert any(entry['result']==state['result'] for entry in held['history'])

    wrong_basis = send(held,'엔진 축출력 기준이에요.',SHORE_RESOURCES,config)
    assert not wrong_basis.get('result') and len(calls)==1
    assert '계산 기준이 다릅니다' in wrong_basis['clarification']['prompt']

    done = send(held,'선내 전기 생산량 기준입니다.',SHORE_RESOURCES,config)
    assert done['interpreter']=='compatible_llm' and not done.get('clarification')
    assert done['extraction']['applied_fields']=={'ship_nox':7}
    assert calls[1]['question']==wording+'\n확인 답변: 선내 전기 생산량 기준입니다.'
    assert done['result']['document']['results']['net']==2475
    validate_result(done['result'])


def test_shore_checks_both_scopes_in_separate_replies_without_reasking_numbers(monkeypatch):
    config,calls = configure(monkeypatch)
    state = None
    for turn in (FULL, USE_AVAILABLE, ELECTRIC, FACTORS):
        state = send(state,turn,SHORE_RESOURCES)
    state = send(state,'7g/kWh는 선박 NOx 계수이고 2g/kWh는 전력 공급 NOx 계수예요.',SHORE_RESOURCES,config)
    assert not calls
    state = send(state,'부두 소비단 기준이에요.',SHORE_RESOURCES,config)
    assert state['extraction']['applied_fields']=={'grid_nox':2}
    assert state['clarification']['choices']==['선내 전기 생산량 기준'] and not state.get('result')
    state = send(state,'선내 전기 생산량 기준',SHORE_RESOURCES,config)
    assert len(calls)==2 and state['extraction']['applied_fields']=={'ship_nox':7}
    assert state['result']['document']['results']['net']==2475


def test_monthly_units_and_korean_money_reach_table_and_calculation(monkeypatch):
    config,calls = configure(monkeypatch)
    state = send(None,COST,config=config)
    state = send(state,'폐수는 한 달에 30세제곱미터, 세제곱미터당 5만 5천 원입니다. 월 환산 설치비는 250만 원이고 기타 월 운영비는 100만 원이에요.',
                 config=config)
    expected = dict(water=30,rate=55000,capital_month=2500000,other=1000000)
    assert len(calls)==2
    assert state['interpreter']=='compatible_llm'
    assert state['extraction']['applied_fields']==expected
    assert all(table(state)[key]==(value,'사용자 입력') for key,value in expected.items())
    assert state['clarification']['field']=='new_rate'
    assert state['result']['document']['trace']['cost']['facility']==5150000


def test_user_can_confirm_scope_and_quantity_in_same_sentence():
    state = send(send(None,PERFORMANCE),MASS)
    state = send(state,'원료 말고 다 만들어진 퇴비 300톤이고요. 물까지 포함한 무게예요. 수분은 60%입니다.')
    values = table(state)
    assert [values[key][0] for key in ('mass','material','basis','moisture')]==[300,'finished','wet',60]
    assert state['clarification']['field']=='in_c'
    assert state['result']['document']['trace']['dry_t']==120


def test_unbound_amount_survives_until_the_user_names_the_table_row(monkeypatch):
    config,calls = configure(monkeypatch)
    state = send(send(None,PERFORMANCE),MASS)
    last = deepcopy(state['result'])
    held = send(state,'그건 60% 정도입니다.',config=config)
    assert not calls
    assert held['fields']==state['fields'] and held['result']==last
    assert 'moisture' in held['input_disambiguation']['fields']
    edited = send(held,'완성 퇴비 수분율',config=config)
    assert '확인 답변: 완성 퇴비 수분율' in calls[0]['question']
    assert edited['extraction']['applied_fields']['moisture']==60
    assert table(edited)['moisture']==(60,'사용자 입력')
    assert table(edited)['mass']==(300,'사용자 입력')
    assert edited['clarification']['field']=='material'


def test_switch_and_return_use_same_validated_manure_inputs():
    state = send(send(send(None,INTERVAL,MANURE_REGIONS),HYD,MANURE_REGIONS),NUMBERS,MANURE_REGIONS)
    original = state['result']
    state = send(state,'이제 단계별로 보여 줘. 축사 안과 저장조, 그리고 외부로 나르는 구간이 각각 얼마나 나와?',MANURE_REGIONS)
    assert state['fields']['mode']=='stages'
    assert table(state,MANURE_REGIONS)['tan']==(800,'사용자 입력')
    assert state['clarification']['field']=='haul_loss'
    assert any(entry['result']==original for entry in state['history'])
    state = send(state,'다시 반출 간격부터 비교해줘.',MANURE_REGIONS)
    assert state['fields']['mode']=='interval'
    assert table(state,MANURE_REGIONS)['days_b']==(7,'사용자 입력')
    assert state['result']['document']['trace']==original['document']['trace']


def test_provider_can_switch_to_a_supported_purpose_from_a_new_description(monkeypatch):
    config,calls = configure(monkeypatch)
    state = send(send(None,COST),FINANCE)
    current = state['result']
    question = '같은 시설에서 빠져나간 돈과 농가 장부에 남은 돈을 분리해서 보여주세요.'
    changed = send(state,question,config=config)
    assert len(calls)==1 and calls[0]['current_view']=='wastewater'
    assert set(calls[0])=={'question','current_view','supported_views'}
    assert changed['interpreter']=='compatible_llm'
    assert changed['extraction']['applied_fields']=={'mode':'incidence'}
    assert table(changed)['water']==(30,'사용자 입력')
    assert changed['clarification']['field']=='avoided'
    assert any(entry['result']==current for entry in changed['history'])


def test_unverifiable_purpose_keeps_the_input_and_last_calculation(monkeypatch):
    config,_ = configure(monkeypatch,bad_purpose=True)
    state = send(send(None,COST),FINANCE)
    held = send(state,'같은 시설에서 빠져나간 돈과 농가 장부에 남은 돈을 분리해서 보여주세요.',config=config)
    assert held['interpreter']=='llm_rejected'
    assert held['fields']==state['fields'] and held['result']==state['result']
    assert not held['extraction']['applied_fields']


def test_semantic_purpose_switch_and_new_operating_cost_in_one_reply(monkeypatch):
    config,calls = configure(monkeypatch)
    state = send(send(None,COST),FINANCE)
    question = '같은 시설에서 빠져나간 돈과 농가 장부에 남은 돈을 분리해서 보여주세요. 기타 월 운영비는 120만 원입니다.'
    changed = send(state,question,config=config)
    assert [call['question'] for call in calls]==[question.split('.')[0],question]
    assert changed['interpreter']=='compatible_llm'
    assert changed['extraction']['applied_fields']=={'mode':'incidence','other':1200000}
    assert table(changed)['other']==(1200000,'사용자 입력')
    assert changed['clarification']['field']=='avoided'
    assert changed['result']['document']['trace']['cost']['facility']==5350000
    assert any(entry['result']==state['result'] for entry in changed['history'])
    restored = send(changed,'다시 폐수 처리비부터 보고 싶어요.',config=config)
    assert restored['fields']['mode']=='wastewater'
    assert table(restored)['other']==(1200000,'사용자 입력')
    assert restored['clarification']['field']=='new_rate'


def test_ambiguous_purpose_keeps_new_input_and_allows_one_choice(monkeypatch):
    config,calls = configure(monkeypatch,bad_purpose=True)
    state = send(send(None,COST),FINANCE)
    wording = '같은 시설에서 빠져나간 돈과 농가 장부에 남은 돈을 분리해서 보여주세요. 기타 월 운영비는 120만 원입니다.'
    held = send(state,wording,config=config)
    assert held['fields']['mode']=='wastewater'
    assert held['extraction']['applied_fields']=={'other':1200000}
    assert held['extraction']['purpose_failure_code']=='schema_mismatch'
    assert table(held)['other']==(1200000,'사용자 입력')
    assert COMPOST_PURPOSES['incidence'] in held['clarification']['choices']
    resumed = send(held,COMPOST_PURPOSES['incidence'],config=config)
    assert len(calls)==3 and resumed['interpreter']=='compatible_llm'
    assert resumed['fields']['mode']=='incidence'
    assert table(resumed)['other']==(1200000,'사용자 입력')
    assert resumed['clarification']['field']=='avoided'


def test_manure_semantic_stage_switch_and_labeled_loss_share(monkeypatch):
    config,calls = configure(monkeypatch,purpose='stages')
    state = send(send(send(None,INTERVAL,MANURE_REGIONS),HYD,MANURE_REGIONS),NUMBERS,MANURE_REGIONS)
    wording = '같은 저장조에서 어디에서 손실이 생기는지 구간을 나눠 보고 싶어요. 운반 TAN 손실률은 5%입니다.'
    changed = send(state,wording,MANURE_REGIONS,config)
    assert len(calls)==2
    assert changed['extraction']['applied_fields']=={'mode':'stages','haul_loss':5}
    assert table(changed,MANURE_REGIONS)['haul_loss']==(5,'사용자 입력')
    assert table(changed,MANURE_REGIONS)['tan']==(800,'사용자 입력')
    assert changed['clarification']['field']=='barn_tan'


@pytest.mark.parametrize('wording,updates,expected_total', [
    ('이제 농가 부담부터 보고 싶어요. 기준 폐수 처리단가는 60,000원/m³로 바꿔줘.',
     {'rate':60000},5300000),
    ('이번에는 감축량은 아니고 농가 부담부터 보고 싶어요. 기타 월 운영비 120만원/월, 기준 폐수 처리단가 6만원/m³로 바꿔줘.',
     {'other':1200000,'rate':60000},5500000),
    ('이제 농가 부담부터 보고 싶어요. 기타 월 운영비를 20% 올려주세요.',
     {'other':1200000},5350000),
    ('농가 부담부터 보고 기타 운영비를 20% 올리고 기준 폐수 처리단가는 6만 원/m³로 바꿔줘.',
     {'other':1200000,'rate':60000},5500000),
])
def test_one_purpose_and_verified_edits_are_applied_together(monkeypatch, wording, updates, expected_total):
    config,calls = configure(monkeypatch)
    state = send(send(None,COST),FINANCE)
    changed = send(state,wording,config=config)
    assert len(calls)==1 and calls[0]['question']==wording
    assert changed['interpreter']=='compatible_llm'
    assert changed['extraction']['applied_fields']=={'mode':'incidence',**updates}
    assert all(table(changed)[key]==(value,'사용자 입력') for key,value in updates.items())
    assert changed['clarification']['field']=='avoided' and not changed.get('purpose_options')
    assert changed['result']['document']['trace']['cost']['facility']==expected_total
    assert any(entry['result']==state['result'] for entry in changed['history'])
    if (edits:=changed['extraction'].get('contextual_edits')):
        assert len(edits)==1
        edit=edits[0]
        assert (edit['key'],edit['before'],edit['after'],edit['operand'])==('other',1000000,1200000,'1.2')
        assert edit['quote'] in wording
    assert bool(changed['extraction'].get('contextual_edits'))==('20%' in wording)
    validate_result(changed['result'])


def test_two_requested_purposes_still_ask_for_priority_and_keep_a_separate_value(monkeypatch):
    config,calls = configure(monkeypatch)
    state = send(send(None,COST),FINANCE)
    changed = send(state,'이제 농가 부담과 폐수 처리비 두 가지 모두 비교해줘. 기타 월 운영비는 120만 원입니다.',config=config)
    assert changed['extraction']['applied_fields']=={'other':1200000}
    assert set(changed['purpose_options'])=={'wastewater','incidence'}
    assert table(changed)['other']==(1200000,'사용자 입력')
    assert len(calls)==1


def test_relative_change_does_not_apply_arithmetic_to_a_new_site(monkeypatch):
    config,calls = configure(monkeypatch)
    resources = {'regions':[*REGIONS['regions'],{'code':'45140','name':'전라북도 익산시'}]}
    state = send(send(None,COST,resources),FINANCE,resources)
    question = '이제 익산시에서 농가 부담부터 보고 싶어요. 기타 월 운영비를 20% 올려주세요.'
    held = send(state,question,resources,config)
    assert held['fields']==state['fields'] and held['result']==state['result']
    assert '새 지역에서 상대 변경' in held['clarification']['prompt']
    assert not calls


def test_unbound_relative_operand_keeps_price_and_applies_after_field_name_only(monkeypatch):
    config,calls = configure(monkeypatch)
    state = send(send(None,COST),FINANCE)
    wording = '이제 농가 부담부터 보고 싶어요. 운영비를 20% 올리고 기준 폐수 처리단가는 6만 원/m³로 바꿔줘.'
    held = send(state,wording,config=config)
    assert held['extraction']['applied_fields']=={'mode':'incidence','rate':60000}
    assert table(held)['rate']==(60000,'사용자 입력')
    assert table(held)['other'][1]=='재확인 필요'
    assert held['clarification']['choices']==['기타 월 운영비(원/월)','처리장 월 총운영비(원/월)']
    assert 'other' not in held['result']['adapter_request']['fields']
    assert held['result']['document']['trace']['cost']['wastewater']['cost']==1800000
    assert 'facility' not in held['result']['document']['trace']['cost']
    assert any(entry['result']==state['result'] for entry in held['history'])

    updated = send(held,'기타 월 운영비',config=config)
    assert calls[1]['question']==wording+'\n확인 답변: 기타 월 운영비'
    assert updated['extraction']['applied_fields']=={'other':1200000}
    assert updated['extraction']['contextual_edits'][0]['unit']=='원/월'
    assert table(updated)['rate']==(60000,'사용자 입력')
    assert updated['result']['document']['trace']['cost']['facility']==5500000
    assert updated['clarification']['field']=='avoided'
    validate_result(updated['result'])


def test_pronoun_retains_relative_operand_and_waits_for_an_exact_field(monkeypatch):
    config,calls = configure(monkeypatch)
    state = send(send(None,COST),FINANCE)
    wording = '이제 농가 부담부터 보고 싶어요. 그 값을 20% 올리고 기준 폐수 처리단가는 6만 원/m³로 바꿔줘.'
    held = send(state,wording,config=config)
    assert held['extraction']['applied_fields']=={'mode':'incidence','rate':60000}
    assert held['input_questions'][0]['fields']==[]
    assert held['input_disambiguation']['bases']['other']==1000000
    assert table(held)['rate']==(60000,'사용자 입력')
    assert 'facility' not in held['result']['document']['trace']['cost']
    done = send(held,'기타 월 운영비',config=config)
    assert calls[-1]['question']==wording+'\n확인 답변: 기타 월 운영비'
    assert done['extraction']['applied_fields']=={'other':1200000}
    assert not done.get('input_questions')
    assert done['result']['document']['trace']['cost']['facility']==5500000
    assert table(done)['rate']==(60000,'사용자 입력')


def test_deferred_relative_edit_does_not_scale_a_newly_replaced_baseline(monkeypatch):
    config,calls = configure(monkeypatch)
    state = send(send(None,COST),FINANCE)
    wording = '이제 농가 부담부터 보고 싶어요. 그 값을 20% 올리고 기준 폐수 처리단가는 6만 원/m³로 바꿔줘.'
    held = send(state,wording,config=config)
    changed = send(held,'기준 폐수 처리단가(원/m³)',config=config)
    assert len(calls)==1 and changed['fields']['rate']==60000
    assert '기준값이 바뀌었습니다' in changed['clarification']['prompt']
    assert changed['input_disambiguation']['refinement']=='value'


@pytest.mark.parametrize('conflict', (
    '기타 운영비를 20% 올리고 기타 월 운영비는 130만 원입니다.',
    '기타 월 운영비 120만원/월, 기타 월 운영비 130만원/월.',
))
def test_disputed_cost_is_held_by_itself_and_numeric_reply_keeps_other_updates(monkeypatch, conflict):
    config,calls = configure(monkeypatch)
    state = send(send(None,COST),FINANCE)
    wording = '이제 농가 부담부터 보고 싶어요. 기준 폐수 처리단가는 6만 원/m³입니다. '+conflict
    held = send(state,wording,config=config)
    assert held['extraction']['applied_fields']=={'mode':'incidence','rate':60000}
    assert held['input_disambiguation']['refinement']=='value'
    assert held['clarification']['field']=='other'
    assert 'facility' not in held['result']['document']['trace']['cost']
    done = send(held,'1,300,000원/월',config=config)
    assert len(calls)==2 and not done.get('input_questions')
    assert table(done)['other']==(1300000,'사용자 입력')
    assert table(done)['rate']==(60000,'사용자 입력')
    assert done['result']['document']['trace']['cost']['facility']==5600000


def test_separate_purpose_sentences_both_survive_the_relative_update(monkeypatch):
    config,calls = configure(monkeypatch)
    state = send(send(None,COST),FINANCE)
    wording = '이제 농가 부담부터 보고 싶어요. 폐수 처리비도 따로 비교해줘. 기타 월 운영비를 20% 올려주세요.'
    held = send(state,wording,config=config)
    assert held['extraction']['applied_fields']=={'other':1200000}
    assert held['clarification']['choices']==[COMPOST_PURPOSES['incidence'],COMPOST_PURPOSES['wastewater']]
    changed = send(held,COMPOST_PURPOSES['incidence'],config=config)
    assert changed['fields']['mode']=='incidence'
    assert changed['clarification']['field']=='avoided'
    assert table(changed)['other']==(1200000,'사용자 입력')
    assert len(calls)==2


@pytest.mark.parametrize('wording',[
    '이번에는 농가 부담을 먼저 보여주세요. 그다음 폐수 처리비를 비교해줘. 변경 폐수 처리단가 70000원/m³.',
    '먼저 농가 부담 보고 그 다음에는 폐수 처리비를 비교해줘. 변경 폐수 처리단가 7만원/m³.',
    '농가 부담을 먼저 보여주세요. 그다음, 폐수 처리비를 비교해줘. 변경 폐수 처리단가 7만원/m³.',
    '농가 부담 먼저 보여주세요. 그다음 폐수 처리비는 변경 폐수 처리단가 7만원/m³로 비교해줘.',
    '농가 부담을 먼저 보여주세요. 폐수 처리비도 따로 비교해줘. 변경 폐수 처리단가 7만원/m³.',
])
def test_explicit_order_only_asks_for_the_current_views_missing_value(monkeypatch,wording):
    config,calls = configure(monkeypatch)
    base = send(send(None,COST),FINANCE)
    first = send(base,wording,config=config)
    assert first['extraction']['applied_fields']=={'mode':'incidence','new_rate':70000}
    assert len(calls)==1
    mode = next(item for item in calls[0]['source_inputs'] if item['key']=='mode')
    assert mode['quote'] in wording
    assert [view['value'] for view in mode['next_views']]==['wastewater']
    assert all(view['quote'] in wording for view in mode['next_views'])
    assert first['clarification']['field']=='avoided' and not first['clarification']['choices']
    assert first['purpose_order']==['wastewater'] and not first.get('purpose_options')
    assert table(first)['new_rate']==(70000,'사용자 입력')
    complete = send(first,'농가 월 회피비용 75만원/월입니다.',config=config)
    assert complete['purpose_kind']=='next'
    assert complete['result']['adapter_request']['pending'] is None
    second = send(complete,'다음 검토',config=config)
    assert len(calls)==3 and second['fields']['mode']=='wastewater'
    assert second['result']['document']['trace']['cost']['wastewater_delta']==450000
    assert not second.get('purpose_order')
    validate_result(second['result'])


def test_three_explicit_views_keep_their_order_through_history_and_next(monkeypatch,tmp_path):
    from clicomap.dashboard.conversation_history import HistoryStore, new_id

    config,calls = configure(monkeypatch)
    base = send(send(None,COST),FINANCE)
    question = ('우선 농가 부담을 보여주고, 이어서 폐수 처리비를 비교하고, 마지막으로 전후 관측도 확인해줘. '
                '변경 폐수 처리단가 70000원/m³. 농가 월 회피비용 75만원/월.')
    first = send(base,question,config=config)
    assert first['fields']['mode']=='incidence' and first['purpose_kind']=='next'
    assert first['purpose_order']==['wastewater','evidence']
    assert first['result']['document']['trace']['cost']['facility']==5150000
    history = HistoryStore(tmp_path/'history.sqlite3')
    owner,thread = new_id(),new_id()
    history.save(owner,thread,first,{},first['messages'])
    first = history.load(owner,thread)['state']
    second = send(first,'다음 검토',config=config)
    assert len(calls)==2 and second['fields']['mode']=='wastewater'
    assert second['result']['document']['trace']['cost']['wastewater_delta']==450000
    assert second['purpose_order']==['evidence']
    third = send(second,'다음 검토',config=config)
    assert len(calls)==3 and third['fields']['mode']=='evidence'
    assert third['clarification']['field']=='a_w' and not third.get('purpose_order')
    assert any(saved['result']==second['result'] for saved in third['history'])


@pytest.mark.parametrize('project,wording,resources,modes,pending',[
    ('compost_control','김제시 공동 퇴비장을 밀폐하고 세정탑을 설치할 계획입니다. '
     '농가 부담을 먼저 보여주고 그다음 폐수 처리비를 비교해줘. '+FINANCE,
     REGIONS,('incidence','wastewater'),'avoided'),
    ('manure_storage','홍성군 돈사 12곳의 분뇨 저장조를 검토합니다. '
     '먼저 단계별 NH3 배출을 보여줘. 그다음 반출 간격을 비교해줘.',
     MANURE_REGIONS,('stages','interval'),'barn_tan'),
    ('alley_policy','부천시 인쇄거리 VOC와 식당 매연이 같은 골목으로 나옵니다. '
     '첫해 예산부터 먼저 비교하고, 그다음 저풍속을 검토해줘.',
     ALLEY_REGIONS,('budget','wind'),'budget'),
])
def test_initial_message_can_select_and_queue_distinct_views(monkeypatch,project,wording,resources,modes,pending):
    config,calls = configure(monkeypatch)
    first = send(None,wording,resources,config)
    assert first['route']==project and first['fields']['mode']==modes[0]
    assert first['purpose_order']==[modes[1]] and first['clarification']['field']==pending
    assert first['fields']['region']==resources['regions'][0]['code']
    assert first['interpreter']=='compatible_llm' and len(calls)==1
    if project=='compost_control':
        assert table(first)['rate']==(55000,'사용자 입력')
        assert first['result']['document']['trace']['cost']['facility']==5150000
    elif project=='manure_storage':
        assert first['fields']['farms']==12


@pytest.mark.parametrize('first,known',[
    ('농가 부담을 먼저 보여주세요','incidence'),
    ('빠져나간 돈과 농가 장부에 남은 돈을 먼저 분리해 보여주세요',None),
])
def test_provider_classifies_ordered_paraphrases_without_reextracting_prior_inputs(monkeypatch,first,known):
    calls = []

    def fake(instruction,payload,schema,**options):
        calls.append(payload)
        if 'purpose_clauses' in payload:
            assert [clause['known'] for clause in payload['purpose_clauses']]==[known,None]
            assert all(clause['quote'] in payload['question'] for clause in payload['purpose_clauses'])
            assert '변경 폐수 처리단가 7만원/m³. 농가 월 회피비용은 75만원/월.' in payload['question']
            return dict(purposes=['incidence','wastewater'])
        return dict(input_ids=[row['id'] for row in payload['source_inputs']])

    monkeypatch.setattr(provider,'request_json',fake)
    previous = send(send(None,COST),FINANCE)
    wording=(f'같은 시설에서 {first}. 그다음 물 처리에 들어가는 돈이 늘면 초기 투자와 비교해서 어떤지 보여줘. '
             '변경 폐수 처리단가 7만원/m³. 농가 월 회피비용은 75만원/월.')
    config=object()
    first_view = send(previous,wording,config=config)
    assert first_view['extraction']['applied_fields']=={'mode':'incidence','new_rate':70000,'avoided':750000}
    assert first_view['purpose_order']==['wastewater'] and first_view['purpose_kind']=='next'
    assert first_view['result']['document']['trace']['cost']['facility']==5150000
    assert {item['key'] for item in calls[1]['source_inputs']}=={'new_rate','avoided'}
    second = send(first_view,'다음 검토',config=config)
    assert second['result']['document']['trace']['cost']['wastewater_delta']==450000


def test_invalid_ordered_purpose_cannot_override_explicit_view(monkeypatch):
    def fake(instruction,payload,schema,**options):
        if 'purpose_clauses' in payload:
            return dict(purposes=['wastewater','incidence'])
        return dict(input_ids=[row['id'] for row in payload['source_inputs']])

    monkeypatch.setattr(provider,'request_json',fake)
    wording = ('김제시 공동 퇴비장을 밀폐하고 세정탑을 달려고 합니다. 농가 부담을 먼저 보여줘. '
               '그다음 물 처리에 드는 돈이 달라지면 어떤지 알려줘. '+FINANCE)
    held = send(None,wording,config=object())
    assert held['route']=='compost_control' and held['result']['document']['mode']=='incidence'
    assert held['clarification']['field']=='avoided'
    assert held['purpose_remaining'][0]['value'] is None
    assert '물 처리에 드는 돈' in held['purpose_remaining'][0]['quote']
    assert held['extraction']['applied_fields']['mode']=='incidence'
    assert table(held)['rate']==(55000,'사용자 입력')
    assert held['fields']['region']=='45210' and not held.get('purpose_order')


@pytest.mark.parametrize('proposed',['unknown','performance'])
def test_later_unrecognized_view_waits_while_first_completes_and_restores(monkeypatch,tmp_path,proposed):
    from clicomap.dashboard.conversation_history import HistoryStore, new_id

    def fake(instruction,payload,schema,**options):
        if 'purpose_clauses' in payload:
            assert [row['known'] for row in payload['purpose_clauses']]==['incidence','unknown','evidence']
            return dict(purposes=['incidence',proposed,'evidence'])
        return dict(input_ids=[row['id'] for row in payload['source_inputs']])

    monkeypatch.setattr(provider,'request_json',fake)
    previous = send(send(None,COST),FINANCE)
    wording = ('농가 부담을 먼저 보여주세요. 그다음 전에 궁금했던 다른 효과도 보여주세요. '
               '마지막으로 전후 관측을 검토해줘. 변경 폐수 처리단가 7만원/m³.')
    config=object()
    first=send(previous,wording,config=config)
    assert first['fields']['mode']=='incidence' and first['clarification']['field']=='avoided'
    assert [slot['value'] for slot in first['purpose_remaining']]==[None,'evidence']
    complete=send(first,'농가 월 회피비용 75만원/월입니다.',config=config)
    assert '전에 궁금했던 다른 효과' in complete['clarification']['prompt']
    assert complete['purpose_kind']=='next' and complete['result']['adapter_request']['pending'] is None
    store=HistoryStore(tmp_path/'history.sqlite3')
    owner,thread=new_id(),new_id()
    store.save(owner,thread,complete,{},complete['messages'])
    reopened=store.load(owner,thread)['state']
    unspecific=send(reopened,'다음 검토',config=config)
    assert unspecific['purpose_remaining']==complete['purpose_remaining']
    assert unspecific['result']==complete['result']
    second=send(unspecific,COMPOST_PURPOSES['wastewater'],config=config)
    assert second['fields']['mode']=='wastewater' and second['purpose_order']==['evidence']
    assert second['result']['document']['trace']['cost']['wastewater_delta']==450000
    third=send(second,'다음 검토',config=config)
    assert third['fields']['mode']=='evidence' and third['clarification']['field']=='a_w'


def test_unordered_initial_message_retains_both_goals_when_more_inputs_arrive(monkeypatch):
    config,_=configure(monkeypatch)
    wording=('김제시 공동 퇴비장을 밀폐할 예정입니다. '
             '농가 부담과 폐수 처리비 두 가지를 같이 보여주세요.')
    asked=send(None,wording,config=config)
    assert asked['route']=='compost_control' and asked['purpose_unselected'] and not asked.get('result')
    assert set(asked['purpose_options'])=={'incidence','wastewater'}
    more=send(asked,FINANCE,config=config)
    assert more['purpose_unselected'] and not more.get('result')
    assert more['fields']['rate']==55000
    first=send(more,COMPOST_PURPOSES['incidence'],config=config)
    assert first['clarification']['field']=='avoided' and not first.get('purpose_unselected')
    assert set(first['purpose_queue'])=={'wastewater'}


@pytest.mark.parametrize('followup,rate,delta',[
    ('다음 검토로 넘어가면서 변경 폐수 처리단가를 8만원/m³로 바꿔줘.',80000,750000),
    ('다음 검토하면서 변경 폐수 처리단가를 10% 올려줘.',77000,660000),
    ('다음 검토, 변경 폐수 처리단가를 7000원/m³ 내려줘.',63000,240000),
    ('변경 폐수 처리단가를 8만원/m³로 바꾸고 다음 검토 보여줘.',80000,750000),
    ('다음 항목에서 변경 폐수 처리단가를 10% 올려줘.',77000,660000),
])
def test_next_review_and_input_edit_are_applied_in_one_message(monkeypatch,followup,rate,delta):
    config,calls=configure(monkeypatch)
    previous=send(send(send(None,COST),FINANCE),
                  '농가 부담을 먼저 보여줘. 그다음 폐수 처리비를 비교해줘. '
                  '농가 월 회피비용 75만원/월. 변경 폐수 처리단가 7만원/m³.')
    result=send(previous,followup,config=config)
    assert result['fields']['mode']=='wastewater'
    assert result['extraction']['applied_fields']=={'mode':'wastewater','new_rate':rate}
    assert result['interpreter']=='compatible_llm' and len(calls)==1
    assert result['fields']['rate']==55000 and result['fields']['avoided']==750000
    assert not result.get('purpose_options') and not result.get('clarification')
    assert result['result']['document']['trace']['cost']['wastewater_delta']==delta
    assert previous['fields']['new_rate']==70000
    validate_result(result['result'])


@pytest.mark.parametrize('confirmation,provider_call',[
    ('그다음은 폐수 처리비를 말한 거야.',False),
    ('그다음은 물 처리에 들어가는 돈을 말한 거야.',True),
    ('폐수 처리비',False),
])
def test_confirmation_selects_only_the_offered_view_and_keeps_later_view(monkeypatch,confirmation,provider_call):
    calls=[]

    def fake(instruction,payload,schema,**options):
        calls.append(payload)
        if 'purpose_clauses' in payload:
            modes={row['key'] for row in payload['supported_views']}
            assert modes=={'performance','wastewater'}
            return dict(purposes=['wastewater'])
        return dict(input_ids=[row['id'] for row in payload['source_inputs']])

    monkeypatch.setattr(provider,'request_json',fake)
    earlier=send(send(send(None,COST),FINANCE),
                 '농가 부담을 먼저 보여주세요. 그다음 전에 궁금했던 다른 효과도 보여주세요. '
                 '마지막으로 전후 관측을 검토해줘. 변경 폐수 처리단가 7만원/m³. 농가 월 회피비용 75만원/월.')
    confirmed=send(earlier,confirmation,config=object())
    assert len(calls)==1 and ('purpose_clauses' in calls[0])==provider_call
    assert confirmed['interpreter']=='compatible_llm'
    assert confirmed['fields']['mode']=='wastewater' and confirmed['purpose_order']==['evidence']
    assert confirmed['result']['document']['trace']['cost']['wastewater_delta']==450000


def test_next_during_pending_inputs_keeps_current_review_and_can_finish_both(monkeypatch):
    config,calls=configure(monkeypatch)
    previous=send(send(send(None,COST),FINANCE),
                  '농가 부담을 먼저 보여줘. 그다음 폐수 처리비를 비교해줘. 변경 폐수 처리단가 7만원/m³.')
    held=send(previous,'다음 검토 보여줘.',config=config)
    assert held['route']==previous['route'] and held['fields']==previous['fields']
    assert held['result']==previous['result'] and held['history']==previous['history']
    assert held['clarification']==previous['clarification'] and not calls
    assert held['purpose_order']==['wastewater']
    assert '현재 검토에 필요한 값' in held['messages'][-1]['content']

    wording='농가 월 회피비용은 75만원/월이고 그다음 검토로 바로 넘어가줘.'
    result=send(held,wording,config=config)
    assert [key for call in calls for key in (r['key'] for r in call['source_inputs'])]==['avoided','mode']
    assert result['fields']['mode']=='wastewater' and result['fields']['avoided']==750000
    assert result['extraction']['applied_fields']=={'avoided':750000,'mode':'wastewater'}
    assert result['result']['document']['trace']['cost']['wastewater_delta']==450000
    assert result['messages'][-3]['content']==held['messages'][-1]['content']
    assert result['messages'][-2]['content']==wording
    first=result['history'][-1]['result']
    assert first['document']['mode']=='incidence' and first['adapter_request']['pending'] is None
    assert first['document']['trace']['cost']['farm_avoided']==750000
    validate_result(first)
    validate_result(result['result'])


def test_advancing_with_a_value_for_the_next_review_does_not_bypass_required_current_input(monkeypatch):
    config,calls=configure(monkeypatch)
    previous=send(send(send(None,COST),FINANCE),
                  '농가 부담을 먼저 보여줘. 그다음 폐수 처리비를 비교해줘. 변경 폐수 처리단가 7만원/m³.')
    result=send(previous,'변경 폐수 처리단가를 8만원/m³로 바꾸고 다음 검토 보여줘.',config=config)
    assert result['fields']['mode']=='incidence' and result['clarification']['field']=='avoided'
    assert result['purpose_order']==['wastewater']
    assert result['fields']['new_rate']==80000
    assert len(calls)==1


def test_saved_next_request_resumes_after_missing_value_and_keeps_original_quote(monkeypatch,tmp_path):
    from clicomap.dashboard.conversation_history import HistoryStore, new_id

    config,calls=configure(monkeypatch)
    previous=send(send(send(None,COST),FINANCE),
                  '농가 부담을 먼저 보여줘. 그다음 폐수 처리비를 비교해줘. 변경 폐수 처리단가 7만원/m³.')
    request='다음 검토로 넘어가면서 변경 폐수 처리단가를 10% 올려줘.'
    held=send(previous,request,config=config)
    assert held['fields']==previous['fields'] and held['result']==previous['result']
    assert held['purpose_advance']['origin']==request and not calls
    store=HistoryStore(tmp_path/'history.sqlite3')
    owner,thread_id=new_id(),new_id()
    store.save(owner,thread_id,held,{},held['messages'])
    loaded=store.load(owner,thread_id)['state']
    answered='75만원/월입니다.'
    updated=send(loaded,answered,config=config)
    assert updated['fields']['mode']=='wastewater' and updated['fields']['new_rate']==77000
    assert updated['fields']['avoided']==750000 and not updated.get('purpose_advance')
    assert updated['extraction']['queued_review_request']==request
    assert updated['extraction']['message']==answered
    assert updated['extraction']['applied_fields']=={'avoided':750000,'mode':'wastewater','new_rate':77000}
    assert [call['question'] for call in calls]==[answered,request]
    assert all(quote in updated['result']['adapter_request']['question'] for quote in (request,answered))
    assert updated['history'][-1]['result']['adapter_request']['fields']['new_rate']==70000
    assert updated['result']['document']['trace']['cost']['wastewater_delta']==660000


def test_navigation_with_edits_on_both_sides_keeps_each_stage_inputs(monkeypatch):
    config,calls=configure(monkeypatch)
    previous=send(send(send(None,COST),FINANCE),
                  '농가 부담을 먼저 보여줘. 그다음 폐수 처리비를 비교해줘. 변경 폐수 처리단가 7만원/m³.')
    request=('농가 월 회피비용은 75만원/월. 다음 검토로 넘어가면서 변경 폐수 처리단가를 10% 올려줘.')
    updated=send(previous,request,config=config)
    assert updated['result']['adapter_request']['question'].endswith(request)
    first=updated['history'][-1]['result']
    assert first['adapter_request']['fields']['avoided']==750000
    assert first['adapter_request']['fields']['new_rate']==70000
    assert updated['result']['adapter_request']['fields']['new_rate']==77000
    assert [row['question'] for row in calls]==['농가 월 회피비용은 75만원/월.',
                                            '다음 검토로 넘어가면서 변경 폐수 처리단가를 10% 올려줘.']
    assert updated['messages'][-2]['content']==request
    assert [row['key'] for row in updated['extraction']['contextual_edits']]==['new_rate']


def test_advance_cancellation_and_no_plan_keep_the_current_result(monkeypatch):
    config,calls=configure(monkeypatch)
    base=send(send(None,COST),FINANCE)
    no_plan=send(base,'다음 검토 보여줘.',config=config)
    assert no_plan['fields']==base['fields'] and no_plan['result']==base['result']
    assert '예약된 다음 검토가 없습니다' in no_plan['messages'][-1]['content'] and not calls
    pending=send(base,'농가 부담을 먼저 보여줘. 그다음 폐수 처리비를 비교해줘.')
    held=send(send(pending,'다음 검토 보여줘.'),'다음 검토는 나중에',config=config)
    assert not held.get('purpose_advance') and held['fields']==pending['fields']
    completed=send(held,'75만원/월입니다.',config=config)
    assert completed['fields']['mode']=='incidence' and completed['purpose_order']==['wastewater']


def test_skip_request_uses_following_input_for_the_remaining_review(monkeypatch):
    config,calls=configure(monkeypatch)
    previous=send(send(send(None,COST),FINANCE),
                  '농가 부담을 먼저 보여주세요. 그다음 전에 궁금했던 다른 효과도 보여주세요. '
                  '마지막으로 전후 관측을 검토해줘. 농가 월 회피비용 75만원/월.')
    text='그 검토는 건너뛰고 나머지부터 보여줘. 이전 퇴비 수분율 55%.'
    updated=send(previous,text,config=config)
    assert updated['fields']['mode']=='evidence' and updated['fields']['a_w']==55
    assert updated['clarification']['field']=='b_w' and not updated.get('purpose_remaining')
    assert {row['key'] for row in calls[0]['source_inputs']}=={'mode','a_w'}


@pytest.mark.parametrize('text',[
    '잘 모르겠어요.', '그 값은 아직 잘 모르겠어요.', '정확히는 아직 확인 못 했어요.', '기록이 없어요.',
])
def test_missing_value_reply_keeps_the_pending_calculation_and_next_review(monkeypatch,text):
    config,calls = configure(monkeypatch)
    base = send(send(None,COST),FINANCE)
    pending = send(base,'농가 부담을 먼저 보여줘. 그다음 폐수 처리비를 비교해줘. 변경 폐수 처리단가 7만원/m³.')
    pending = send(pending,'다음 검토 보여줘.')
    held = send(pending,text,config=config)
    for key in ('route','fields','result','clarification','purpose_advance','purpose_queue'):
        assert held[key]==pending[key]
    assert not calls and held['extraction']['read_only']
    assert held['messages'][-2]['content']==text and '입력표에 남겨' in held['messages'][-1]['content']
    resolved = send(held,'75만원/월입니다.',config=config)
    assert resolved['fields']['mode']=='wastewater' and resolved['fields']['avoided']==750000
    assert resolved['result']['document']['trace']['cost']['wastewater_delta']==450000
    assert len(calls)==2 and not resolved.get('review_draft')


def test_no_next_does_not_apply_an_edit_until_its_purpose_is_confirmed(monkeypatch,tmp_path):
    from clicomap.dashboard.conversation_history import HistoryStore, new_id

    config,calls = configure(monkeypatch)
    base = send(send(send(None,COST),FINANCE),'변경 폐수 처리단가 7만원/m³.')
    request = '다음 항목에서 변경 폐수 처리단가를 8만원/m³로 바꿔줘.'
    held = send(base,request,config=config)
    assert '예약된 다음 검토가 없습니다' in held['messages'][-1]['content']
    assert held['fields']==base['fields'] and held['result']==base['result'] and not calls
    wrong = send(held,'전후 관측',config=config)
    assert '해당 검토의 계산에 쓰이지' in wrong['messages'][-1]['content']
    assert wrong['fields']==base['fields'] and wrong['result']==base['result']
    assert wrong['review_draft']['origin']==request
    owner,thread = new_id(),new_id()
    store = HistoryStore(tmp_path/'history.sqlite')
    store.save(owner,thread,wrong,{},wrong['messages'])
    reopened = store.load(owner,thread)['state']
    resolved = send(reopened,COMPOST_PURPOSES['wastewater'],config=config)
    assert table(resolved)['new_rate']==(80000,'사용자 입력') and not resolved.get('review_draft')
    assert resolved['result']['document']['trace']['cost']['wastewater_delta']==750000
    assert resolved['extraction']['queued_review_request']==request
    assert request in resolved['result']['adapter_request']['question']
    assert resolved['messages'][-2]['content']==COMPOST_PURPOSES['wastewater']
    validate_result(resolved['result'])
    cancelled = send(held,'다음 검토는 나중에',config=config)
    assert not cancelled.get('review_draft') and cancelled['fields']==base['fields']
    ordinal = send(held,'두 번째')
    assert ordinal['fields']['new_rate']==80000 and not ordinal.get('review_draft')
    assert ordinal['result']['document']['trace']['cost']['wastewater_delta']==750000


@pytest.mark.parametrize(('text','view'),[
    ('해당 금액은 담당 부서에 확인해야 해요.','대화'),
    ('잘은 모르겠는데 그래도 지금 나온 비용만 먼저 볼 수 있나요?','결과'),
])
def test_unbound_reply_cannot_replace_an_active_review_or_its_partial_result(text,view):
    base = send(send(None,COST),FINANCE)
    held = send(base,text)
    assert held['route']==base['route'] and held['fields']==base['fields']
    assert held['result']==base['result'] and held['clarification']==base['clarification']
    assert held['view_request']==view and held['extraction']['read_only']
    new = send(held,'새 질문을 할게요.')
    assert not new.get('route') or new['route']!=held['route']


@pytest.mark.parametrize(('reply','key','amount','base','alternative'),[
    ('단가는 9만원/m³가 맞아요.','new_rate',90000,55000,90000),
    ('근데 실제 계약 단가는 9만원/m³로 정정합니다.','new_rate',90000,55000,90000),
    ('단가는 8만원 말고 9만원/m³로 바꿔주세요.','new_rate',90000,55000,90000),
    ('변경 폐수 처리단가 9만원/m³로 바꿔줘.','new_rate',90000,55000,90000),
    ('9만원/m³가 맞아요.','new_rate',90000,55000,90000),
    ('기준 폐수 처리단가는 6만원/m³입니다.','rate',60000,60000,80000),
])
def test_current_correction_takes_precedence_only_for_the_same_field(monkeypatch,reply,key,amount,base,alternative):
    config,calls = configure(monkeypatch)
    previous = send(send(send(None,COST),FINANCE),'변경 폐수 처리단가 7만원/m³.')
    draft = send(previous,'다음 항목에서 변경 폐수 처리단가를 8만원/m³로 바꿔줘.',config=config)
    current = '폐수 처리비. '+reply
    updated = send(draft,current,config=config)
    assert updated['interpreter']=='compatible_llm' and len(calls)==1
    assert table(updated)['rate']==(base,'사용자 입력') and table(updated)['new_rate']==(alternative,'사용자 입력')
    assert updated['extraction']['applied_fields'][key]==amount
    assert next(row for row in calls[0]['source_inputs'] if row['key']==key)['quote'] in current
    if key=='new_rate':
        assert all(row['value']!=80000 for row in calls[0]['source_inputs'])
    result = updated['result']
    assert result['document']['trace']['cost']['wastewater_delta']==30*(alternative-base)
    validate_result(result)


def test_ambiguous_correction_prompts_once_and_preserves_the_other_deferred_field(monkeypatch):
    config,calls = configure(monkeypatch)
    previous = send(send(send(None,COST),FINANCE),'변경 폐수 처리단가 7만원/m³.')
    draft = send(previous,'다음 항목에서 기준 폐수 처리단가 6만원/m³, 변경 폐수 처리단가 8만원/m³.')
    request = '폐수 처리비. 단가는 9만원/m³가 맞아요.'
    pending = send(draft,request,config=config)
    assert '정정한 값을 어느 항목에 적용할까요' in pending['clarification']['prompt']
    assert table(pending)['rate']==(60000,'재확인 필요') and table(pending)['new_rate']==(80000,'재확인 필요')
    assert 'wastewater_delta' not in pending['result']['document']['trace']['cost']
    selected = send(pending,'변경 폐수 처리단가',config=config)
    assert selected['fields']['rate']==60000 and selected['fields']['new_rate']==90000
    assert selected['result']['document']['trace']['cost']['wastewater_delta']==900000
    assert not selected.get('input_questions') and len(calls)==2
    validate_result(selected['result'])


def test_wrong_units_prevent_the_deferred_value_from_silently_being_used(monkeypatch):
    config,_ = configure(monkeypatch)
    previous = send(send(send(None,COST),FINANCE),'변경 폐수 처리단가 7만원/m³.')
    draft = send(previous,'다음 항목에서 변경 폐수 처리단가를 8만원/m³로 바꿔줘.')
    pending = send(draft,'폐수 처리비. 단가는 9만원/월입니다.',config=config)
    assert '정정값의 단위를 확인' in pending['clarification']['prompt']
    assert pending['fields']['new_rate']==70000 and pending['fields']['rate']==55000
    assert 'wastewater_delta' not in pending['result']['document']['trace']['cost']
    confirmed = send(pending,'9만원/m³입니다.',config=config)
    assert confirmed['fields']['new_rate']==90000 and not confirmed['clarification']


@pytest.mark.parametrize(('wording','kind','base','after','operator'),[
    ('방금 말한 변경 폐수 처리단가를 10% 더 올려줘.','deferred',80000,88000,'× 1.1'),
    ('기존 확정 단가에서 변경 폐수 처리단가를 10% 올려줘.','confirmed',70000,77000,'× 1.1'),
    ('방금 적은 값에서 10% 더 올려줘.','deferred',80000,88000,'× 1.1'),
    ('보류해 둔 변경 폐수 처리단가에서 1,000원/m³ 더 올려줘.','deferred',80000,81000,'+ 1,000 원/m³'),
])
def test_relative_edit_uses_the_explicit_version_of_the_input(monkeypatch,wording,kind,base,after,operator):
    from clicomap.dashboard.model_implementation import _relative_rows

    config,calls = configure(monkeypatch)
    previous = send(send(send(None,COST),FINANCE),'변경 폐수 처리단가 7만원/m³.')
    draft = send(previous,'다음 항목에서 변경 폐수 처리단가를 8만원/m³로 바꿔줘.')
    updated = send(draft,'폐수 처리비. '+wording,config=config)
    assert table(updated)['new_rate']==(after,'사용자 입력') and not updated.get('clarification')
    assert updated['result']['document']['trace']['cost']['wastewater_delta']==30*(after-55000)
    [edit] = updated['extraction']['contextual_edits']
    assert (edit['base_kind'],edit['before'],edit['after'])==(kind,base,after)
    assert previous['result'] in [entry['result'] for entry in updated['history']]
    verified = next(candidate for candidate in calls[0]['source_inputs'] if candidate['key']=='new_rate')
    assert verified['base_kind']==kind and verified['existing_value']==base and verified['value']==after
    if kind=='deferred':
        assert verified['base_quote'] in calls[0]['question']
    [(source,formula,analysis)] = _relative_rows([edit],updated['result']['adapter_request'])
    assert source.expression.startswith(f"{'보류한 값' if kind=='deferred' else '확정한 값'} {base:,}")
    assert formula.expression==f'{base:,} 원/m³ {operator} = {after:,} 원/m³'
    assert analysis.expression==f'{after:,} 원/m³ · 계산에 적용'
    validate_result(updated['result'])


def test_ambiguous_relative_basis_can_be_resolved_after_reopening(monkeypatch,tmp_path):
    from clicomap.dashboard.conversation_history import HistoryStore, new_id

    config,calls = configure(monkeypatch)
    previous = send(send(send(None,COST),FINANCE),'변경 폐수 처리단가 7만원/m³.')
    first = '다음 항목에서 변경 폐수 처리단가를 8만원/m³로 바꿔줘.'
    draft = send(previous,first)
    wording = '폐수 처리비. 변경 폐수 처리단가를 10% 올려줘.'
    waiting = send(draft,wording,config=config)
    assert waiting['clarification']['choices']==['확정한 값 70,000 원/m³','보류한 값 80,000 원/m³']
    assert table(waiting)['new_rate']==(80000,'재확인 필요')
    assert 'new_rate' not in waiting['result']['adapter_request']['fields']
    assert 'wastewater_delta' not in waiting['result']['document']['trace']['cost']
    db = HistoryStore(tmp_path/'conversation.sqlite3')
    owner,thread = new_id(),new_id()
    db.save(owner,thread,waiting,{},waiting['messages'])
    restored = db.load(owner,thread)['state']
    for selection,kind,value in [('보류한 값','deferred',88000),('첫 번째','confirmed',77000)]:
        updated = send(restored,selection,config=config)
        assert updated['extraction']['interpreter']=='compatible_llm'
        assert updated['extraction']['contextual_edits'][0]['base_kind']==kind
        assert waiting['fields']['rate']==updated['fields']['rate']==55000
        assert updated['fields']['new_rate']==value and not updated.get('input_questions')
        assert updated['result']['document']['trace']['cost']['wastewater_delta']==30*(value-55000)
        assert wording in calls[-1]['question']
        if kind=='deferred':
            assert first in calls[-1]['question']
        validate_result(updated['result'])


@pytest.mark.parametrize(('correction','base','after','key'),[
    ('변경 쪽이요. 그런데 실제론 9만 5천원/m³예요.',60000,95000,'new_rate'),
    ('첫 번째. 실제론 6만 2천원/m³입니다.',62000,80000,'rate'),
])
def test_field_choice_and_replacement_amount_can_be_conveyed_together(monkeypatch,correction,base,after,key):
    config,calls = configure(monkeypatch)
    previous = send(send(send(None,COST),FINANCE),'변경 폐수 처리단가 7만원/m³.')
    draft = send(previous,'다음 항목에서 기준 폐수 처리단가 6만원/m³, 변경 폐수 처리단가 8만원/m³.')
    waiting = send(draft,'폐수 처리비. 단가는 9만원/m³가 맞아요.',config=config)
    updated = send(waiting,correction,config=config)
    assert updated['fields']['rate']==base and updated['fields']['new_rate']==after
    assert updated['extraction']['ai_updates']=={key:updated['fields'][key]}
    assert calls[-1]['source_inputs'][0]['quote']==correction
    assert updated['result']['document']['trace']['cost']['wastewater_delta']==30*(after-base)
    assert not updated.get('input_questions')
    validate_result(updated['result'])


@pytest.mark.parametrize(('reply','rate','other','facility','factor'),[
    ('보류한 값으로요. 그런데 10% 말고 15% 올려줘.',92000,1000000,6260000,'1.15'),
    ('보류한 값으로요. 15%로 바꿔주세요.',92000,1000000,6260000,'1.15'),
    ('확정한 값으로요. 기타 월 운영비는 120만원/월이에요.',77000,1200000,6010000,'1.1'),
    ('보류한 값으로요. 그런데 10% 말고 15% 올려줘. 기타 월 운영비는 120만원/월이에요.',
     92000,1200000,6460000,'1.15'),
])
def test_basis_reply_can_update_a_rate_and_add_an_independent_input(monkeypatch,reply,rate,other,facility,factor):
    from clicomap.dashboard.model_implementation import _relative_rows

    config,calls = configure(monkeypatch)
    old = send(send(send(None,COST),FINANCE),'변경 폐수 처리단가 7만원/m³.')
    draft = send(old,'다음 항목에서 변경 폐수 처리단가를 8만원/m³로 바꿔줘.')
    pending = send(draft,'폐수 처리비. 변경 폐수 처리단가를 10% 올려줘.',config=config)
    updated = send(pending,reply,config=config)
    result = updated['result']
    assert not updated.get('clarification') and updated['interpreter']=='compatible_llm'
    assert updated['fields']['new_rate']==rate and updated['fields']['other']==other
    assert result['document']['trace']['cost']['new_facility']==facility
    assert result['document']['trace']['cost']['wastewater_delta']==30*(rate-55000)
    edits = updated['extraction']['contextual_edits']
    assert len(calls)==2 and edits[0]['operand']==factor
    assert calls[-1]['source_inputs'][0]['existing_value']==(70000 if rate==77000 else 80000)
    if other!=1000000:
        assert [row['key'] for row in edits]==['new_rate','other']
        assert 'base_kind' not in edits[1]
        assert updated['extraction']['applied_fields']=={'new_rate':rate,'other':other}
        assert _relative_rows(edits,result['adapter_request'])[1][1].expression=='1,200,000 원/월 · 입력값 대입'
    validate_result(result)


@pytest.mark.parametrize('intervening_turns',[0,20])
def test_unit_retry_preserves_the_basis_choice_and_revised_rate(monkeypatch,intervening_turns):
    from clicomap.dashboard.model_implementation import _relative_rows

    config,calls = configure(monkeypatch)
    old = send(send(send(None,COST),FINANCE),'변경 폐수 처리단가 7만원/m³.')
    draft = send(old,'다음 항목에서 변경 폐수 처리단가를 8만원/m³로 바꿔줘.')
    pending = send(draft,'폐수 처리비. 변경 폐수 처리단가를 10% 올려줘.',config=config)
    first = send(pending,'보류한 값으로요. 10% 말고 15% 올려줘. 기타 월 운영비는 120만원/m³입니다.',config=config)
    assert '기타 월 운영비' in first['clarification']['prompt']
    assert first['result']==pending['result'] and len(calls)==1
    for _ in range(intervening_turns):
        first = send(first,'고마워요.')
    final = send(first,'120만원/월입니다.',config=config)
    assert final['fields']['new_rate']==92000 and final['fields']['other']==1200000
    assert final['result']['document']['trace']['cost']['new_facility']==6460000
    assert [op.get('base_kind') for op in final['extraction']['contextual_edits']]==['deferred',None]
    assert len(_relative_rows(final['extraction']['contextual_edits'],final['result']['adapter_request']))==2
    assert len(calls)==2 and not final.get('clarification')


@pytest.mark.parametrize('answer',[
    '130만원/월로요. 월 환산 설치비도 300만원/월로 바꿔줘.',
    '월 환산 설치비는 월 300만원으로 바꿔줘. 기타 월 운영비는 130만원/월입니다.',
])
def test_unit_retry_can_add_an_independent_change(monkeypatch, answer):
    from clicomap.dashboard.model_implementation import _relative_rows

    config,calls = configure(monkeypatch)
    old = send(send(send(None,COST),FINANCE),'변경 폐수 처리단가 7만원/m³.')
    draft = send(old,'다음 항목에서 변경 폐수 처리단가를 8만원/m³로 바꿔줘.')
    pending = send(draft,'폐수 처리비. 변경 폐수 처리단가를 10% 올려줘.',config=config)
    held = send(pending,'확정한 값으로요. 기타 월 운영비는 130만원/m³로 적용해줘.',config=config)
    assert held['input_disambiguation']['refinement']=='value' and '기타 월 운영비' in held['clarification']['prompt']
    assert held['result']==pending['result'] and len(calls)==1
    result = send(held,answer,config=config)
    expected = {'new_rate':77000,'other':1300000,'capital_month':3000000}
    assert result['extraction']['ai_updates']==expected
    assert result['result']['document']['trace']['cost']['new_facility']==6610000
    assert not result.get('clarification') and len(calls)==2
    rows = _relative_rows(result['extraction']['contextual_edits'],result['result']['adapter_request'])
    assert [row[1].expression for row in rows]==[
        '70,000 원/m³ × 1.1 = 77,000 원/m³','1,300,000 원/월 · 입력값 대입','3,000,000 원/월 · 입력값 대입']


@pytest.mark.parametrize('answer',[
    '단위는 원/월이에요. 월 환산 설치비도 300만원/월로 바꿔줘.',
    '월 환산 설치비는 월 300만원으로 바꿔줘. 기타 월 운영비 단위만 원/월로 고쳐줘.',
])
def test_unit_only_correction_uses_the_prior_amount_and_latest_unit(monkeypatch, answer):
    from clicomap.dashboard.model_implementation import _relative_rows

    config,calls = configure(monkeypatch)
    old = send(send(send(None,COST),FINANCE),'변경 폐수 처리단가 7만원/m³.')
    draft = send(old,'다음 항목에서 변경 폐수 처리단가를 8만원/m³로 바꿔줘.')
    pending = send(draft,'폐수 처리비. 변경 폐수 처리단가를 10% 올려줘.',config=config)
    held = send(pending,'확정한 값으로요. 기타 월 운영비는 130만원/m³로 적용해줘.',config=config)
    assert held['result']==pending['result']
    result = send(held,answer,config=config)
    expected = {'new_rate':77000,'other':1300000,'capital_month':3000000}
    assert result['extraction']['ai_updates']==expected
    assert result['result']['document']['trace']['cost']['new_facility']==6610000
    assert not result.get('clarification') and len(calls)==2
    proof = next(item for item in calls[-1]['source_inputs'] if item['key']=='other')
    assert proof['quote'] in answer and '130만원/m³' in proof['amount_quote']
    assert proof['amount_quote'] in calls[-1]['question']
    adapter = result['result']['adapter_request']
    assert proof['amount_quote'] in adapter['question'] and proof['quote'] in adapter['question']
    rows = _relative_rows(result['extraction']['contextual_edits'],adapter)
    assert rows[1][1].expression=='1,300,000 원/월 · 단위 정정'
    validate_result(result['result'])


def test_cancelled_change_keeps_confirmed_value_and_calculates_the_other_draft(monkeypatch):
    config,calls = configure(monkeypatch)
    old = send(send(send(None,COST),FINANCE),'변경 폐수 처리단가 7만원/m³.')
    draft = send(old,'다음 항목에서 변경 폐수 처리단가를 8만원/m³로 바꿔줘.')
    pending = send(draft,'폐수 처리비. 변경 폐수 처리단가를 10% 올려줘.',config=config)
    held = send(pending,'확정한 값으로요. 기타 월 운영비는 130만원/m³로 적용해줘.',config=config)
    final = send(held,'기타 월 운영비는 이번 변경에서 빼고 기존대로 써줘.',config=config)
    assert final['fields']['other']==1000000 and final['fields']['new_rate']==77000
    assert final['result']['document']['trace']['cost']['new_facility']==5810000
    assert final['extraction']['ai_updates']=={'new_rate':77000}
    assert final['extraction']['retained_fields']=={'other':1000000}
    assert not (final.get('clarification') or final.get('input_disambiguation'))
    assert len(calls)==2
    assert [item['operation'] for item in calls[-1]['source_inputs']]==['scale','retain']
    assert calls[-1]['source_inputs'][1]['value']==1000000
    validate_result(final['result'])


def test_unit_confirmation_uses_last_repeated_amount_after_another_unit_error(monkeypatch):
    config,calls = configure(monkeypatch)
    old = send(send(send(None,COST),FINANCE),'변경 폐수 처리단가 7만원/m³.')
    draft = send(old,'다음 항목에서 변경 폐수 처리단가를 8만원/m³로 바꿔줘.')
    pending = send(draft,'폐수 처리비. 변경 폐수 처리단가를 10% 올려줘.',config=config)
    held = send(pending,'확정한 값으로요. 기타 월 운영비는 130만원/m³로 적용해줘.',config=config)
    retried = send(held,'140만원/m³입니다. 월 환산 설치비는 300만원/월입니다.',config=config)
    assert retried['result']==held['result'] and len(calls)==1
    final = send(retried,'원/월이 맞아요.',config=config)
    assert final['extraction']['ai_updates']=={'new_rate':77000,'other':1400000,'capital_month':3000000}
    proof = next(item for item in calls[-1]['source_inputs'] if item['key']=='other')
    assert proof['amount_quote']=='140만원/m³입니다' and proof['quote']=='원/월이 맞아요.'
    assert final['result']['document']['trace']['cost']['new_facility']==6710000


@pytest.mark.parametrize('answer',['금액은 그대로이고 단위만 원/월이 맞아요.',
                                    '금액은 그대로. 단위만 원/월로 고쳐줘.'])
def test_amount_unchanged_phrase_leaves_the_original_number_in_the_unit_repair(monkeypatch,answer):
    config,calls = configure(monkeypatch)
    old = send(send(send(None,COST),FINANCE),'변경 폐수 처리단가 7만원/m³.')
    draft = send(old,'다음 항목에서 변경 폐수 처리단가를 8만원/m³로 바꿔줘.')
    pending = send(draft,'폐수 처리비. 변경 폐수 처리단가를 10% 올려줘.',config=config)
    held = send(pending,'확정한 값으로요. 기타 월 운영비는 130만원/m³로 적용해줘.',config=config)
    final = send(held,answer,config=config)
    assert final['extraction']['ai_updates']=={'new_rate':77000,'other':1300000}
    assert final['result']['document']['trace']['cost']['new_facility']==6110000
    value = next(row for row in calls[-1]['source_inputs'] if row['key']=='other')
    assert value['quote'] in answer and '130만원/m³' in value['amount_quote']


def test_unit_corrected_draft_retains_both_citations_as_a_relative_base(monkeypatch,tmp_path):
    from clicomap.dashboard.conversation_history import HistoryStore, new_id
    from clicomap.dashboard.model_implementation import _relative_rows

    config,calls = configure(monkeypatch)
    old = send(send(send(None,COST),FINANCE),'변경 폐수 처리단가 7만원/m³.')
    draft = send(old,'다음 항목에서 변경 폐수 처리단가를 8만원/m³로 바꿔줘.')
    pending = send(draft,'폐수 처리비. 변경 폐수 처리단가를 10% 올려줘.',config=config)
    held = send(pending,'확정한 값으로요. 기타 월 운영비는 130만원/m³로 적용해줘.',config=config)
    corrected = send(held,'단위는 원/월이에요. 건물가액은 4억원입니다.',config=config)
    assert corrected['result']==held['result'] and len(calls)==1
    store=HistoryStore(tmp_path/'history.sqlite3')
    owner,thread=new_id(),new_id()
    store.save(owner,thread,corrected,{},corrected['messages'])
    restored=store.load(owner,thread)['state']
    wording='건물가액은 빼고 보류해 둔 기타 월 운영비를 10% 올려줘.'
    final=send(restored,wording,config=config)
    result=final['result']
    assert final['extraction']['ai_updates']=={'new_rate':77000,'other':1430000}
    assert result['document']['trace']['cost']['new_facility']==6240000
    assert not final.get('clarification') and len(calls)==2
    origin=next(row for row in calls[-1]['source_inputs'] if row['key']=='other')
    assert origin['existing_value']==1300000 and '130만원/m³' in origin['base_amount_quote']
    assert origin['base_quote']=='단위는 원/월이에요'
    for key in ('quote','base_quote','base_amount_quote'):
        assert origin[key] in calls[-1]['question'] and origin[key] in result['adapter_request']['question']
    [_,(input_cell,equation,output)] = _relative_rows(final['extraction']['contextual_edits'],result['adapter_request'])
    assert origin['base_amount_quote'] in input_cell.expression and origin['base_quote'] in input_cell.expression
    assert equation.expression=='1,300,000 원/월 × 1.1 = 1,430,000 원/월'
    assert output.expression=='1,430,000 원/월 · 계산에 적용'
    validate_result(result)


@pytest.mark.parametrize('at_history_limit',[False,True])
def test_provider_retry_reuses_saved_input_after_transport_failure(monkeypatch,tmp_path,at_history_limit):
    from clicomap.assistant import conversation
    from clicomap.assistant.grounded_reply import PROVIDER_RETRY_ACTION, provider_retry
    from clicomap.dashboard.conversation_history import HistoryStore, new_id

    attempted=[]
    contexts=[]
    respond_turn=conversation._respond_turn

    def observe_context(state,text,*args,**kwargs):
        if text==FINANCE:
            contexts.append(deepcopy(state['messages']))
        return respond_turn(state,text,*args,**kwargs)

    def checking(instruction,payload,schema,**options):
        attempted.append(payload['question'])
        if len(attempted)==1:
            raise provider.ProviderError('connection')
        if len(attempted)==2:
            raise provider.ProviderError('timeout')
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',checking)
    monkeypatch.setattr(conversation,'_respond_turn',observe_context)
    config=object()
    before=send(None,COST)
    if at_history_limit:
        for _ in range(19):
            before=send(before,'아직 확인 중입니다.')
        assert len(before['messages'])==40 and before['messages'][0]['content']==COST
    failure=send(before,FINANCE,config=config)
    assert attempted==[FINANCE,FINANCE]
    assert failure['interpreter']=='llm_rejected' and failure['result']==before['result']
    assert failure['fields']==before['fields'] and failure['clarification']==before['clarification']
    assert failure['extraction']['applied_fields']=={} and provider_retry(failure)['question']==FINANCE
    disabled=send(failure,PROVIDER_RETRY_ACTION)
    assert len(attempted)==2 and provider_retry(disabled)['question']==FINANCE
    store=HistoryStore(tmp_path/'history.sqlite3')
    owner,thread=new_id(),new_id()
    store.save(owner,thread,disabled,{},disabled['messages'])
    restored=store.load(owner,thread)['state']
    verified=send(restored,PROVIDER_RETRY_ACTION,config=config)
    assert attempted==[FINANCE]*3
    assert contexts==[before['messages']]*2
    assert verified['fields']['capital_month']==2500000
    assert verified['extraction']['interpreter']=='compatible_llm' and provider_retry(verified) is None
    assert verified['extraction']['retried_question']==FINANCE
    assert verified['messages'][-2]['content']==PROVIDER_RETRY_ACTION
    original_turns=[row for row in verified['messages'] if row=={'role':'user','content':FINANCE}]
    assert len(original_turns)==1 and verified['revision']==disabled['revision']+1
    next_result=send(verified,'변경 폐수 처리단가 7만원/m³.',config=config)
    assert next_result['result']['document']['trace']['cost']['new_facility']==5600000
    validate_result(next_result['result'])


def test_first_calculation_screen_shows_all_four_edits_and_key_outputs():
    from streamlit.testing.v1 import AppTest

    old = send(send(send(None,COST),FINANCE),'변경 폐수 처리단가 7만원/m³.')
    draft = send(old,'다음 항목에서 변경 폐수 처리단가를 8만원/m³로 바꿔줘.')
    pending = send(draft,'폐수 처리비. 변경 폐수 처리단가를 10% 올려줘.')
    held = send(pending,'확정한 값으로요. 기타 월 운영비는 130만원/m³로 적용해줘.')
    final=send(held,'130만원/월로요. 월 환산 설치비도 300만원/월. 변경 월 폐수량은 40m³/월입니다.')
    app = AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.model_implementation import render\n'
                              'render(st.session_state["state"])', default_timeout=30)
    app.session_state['state'] = final
    app.run()
    assert not app.exception
    first = next(node.proto.body for node in app.get('html') if 'cw-calculation-record' in node.proto.body)
    for expected in ('70,000 원/m³ × 1.1 = 77,000 원/m³','1,300,000 원/월 · 입력값 대입',
                     '3,000,000 원/월 · 입력값 대입','40 m³/월 · 입력값 대입',
                     '3,080,000 − 1,650,000 = 1,430,000 원/월','7,380,000 원/월'):
        assert expected in first


@pytest.mark.parametrize('request_text',['현재 계산 결과만 먼저 볼래요.','직전 확정 결과만 보여줘.'])
def test_previous_completed_result_can_be_opened_then_the_draft_resumed(monkeypatch,tmp_path,request_text):
    from clicomap.assistant.grounded_reply import saved_result_projection
    from clicomap.dashboard.conversation_history import HistoryStore, new_id

    config,calls = configure(monkeypatch)
    old = send(send(send(None,COST),FINANCE),'변경 폐수 처리단가 7만원/m³.')
    draft = send(old,'다음 항목에서 변경 폐수 처리단가를 8만원/m³로 바꿔줘.')
    pending = send(draft,'폐수 처리비. 변경 폐수 처리단가를 10% 올려줘.',config=config)
    held = send(pending,'확정한 값으로요. 건물가액은 4억원입니다. 기타 월 운영비는 120만원/월.',config=config)
    viewing = send(held,request_text,config=config)
    assert viewing['view_request']=='결과' and viewing['extraction']['read_only']
    assert viewing['fields']==held['fields'] and viewing['result']==held['result']
    assert viewing['clarification']==held['clarification'] and viewing['input_disambiguation']==held['input_disambiguation']
    assert len(calls)==1
    store=HistoryStore(tmp_path/'history.sqlite3')
    owner,thread = new_id(),new_id()
    store.save(owner,thread,viewing,{},viewing['messages'])
    reopened=store.load(owner,thread)['state']
    display=saved_result_projection(reopened)
    assert display['result']==old['result'] and display['result_revision']==old['revision']
    assert display['result']['document']['trace']['cost']['new_facility']==5600000
    assert reopened['result']==held['result']
    final=send(reopened,'건물가액은 빼고 계산해줘.',config=config)
    assert final['extraction']['ai_updates']=={'new_rate':77000,'other':1200000}
    assert final['result']['document']['trace']['cost']['new_facility']==6010000
    assert saved_result_projection(final) is None and len(calls)==2


@pytest.mark.parametrize(('version','base','new_other','cost'),[
    ('보류해 둔',1200000,1320000,6130000),
    ('확정한',1000000,1100000,5910000),
])
def test_compound_relative_edits_use_independent_named_bases(monkeypatch,version,base,new_other,cost):
    from clicomap.dashboard.model_implementation import _relative_rows

    config,calls = configure(monkeypatch)
    old = send(send(send(None,COST),FINANCE),'변경 폐수 처리단가 7만원/m³.')
    draft = send(old,'다음 항목에서 변경 폐수 처리단가를 8만원/m³로 바꿔줘.')
    pending = send(draft,'폐수 처리비. 변경 폐수 처리단가를 10% 올려줘.',config=config)
    choice = '확정한 값으로요. 건물가액은 4억원입니다. 기타 월 운영비는 120만원/월.'
    held = send(pending,choice,config=config)
    wording = f'건물가액은 빼고 {version} 기타 월 운영비를 10% 올려줘.'
    final = send(held,wording,config=config)
    assert not final.get('clarification') and len(calls)==2
    result = final['result']
    assert final['extraction']['ai_updates']=={'new_rate':77000,'other':new_other}
    assert result['document']['trace']['cost']['new_facility']==cost
    factors = {item['key']:(item['existing_value'],item['base_kind']) for item in calls[-1]['source_inputs']}
    expected_origin = 'deferred' if base==1200000 else 'confirmed'
    assert factors=={'new_rate':(70000,'confirmed'),'other':(base,expected_origin)}
    if expected_origin=='deferred':
        assert calls[-1]['source_inputs'][1]['base_quote'] in result['adapter_request']['question']
    table = _relative_rows(final['extraction']['contextual_edits'],result['adapter_request'])
    assert table[1][1].expression==f'{base:,} 원/월 × 1.1 = {new_other:,} 원/월'
    validate_result(result)


@pytest.mark.parametrize(('answers','final_cost','expected'),[
    (('보류한 값으로요. 20% 대신 15% 올려줘. 기타 월 운영비는 120만원/월입니다.',
      '15%로요.'),6460000,{'new_rate':92000,'other':1200000}),
    (('확정한 값으로요. 기타 월 운영비는 120만원/월. 건물가액은 4억원입니다.',
      '건물가액은 빼고 계산해줘.'),6010000,{'new_rate':77000,'other':1200000}),
    (('확정한 값으로요. 건물가액은 4억원입니다. 기타 월 운영비는 120만원/월.',
      '지금은 모르겠어요.',
      '월 환산 설치비는 300만원/월입니다.'),6510000,{'new_rate':77000,'other':1200000,'capital_month':3000000}),
])
def test_incomplete_compound_reply_resumes_from_saved_choices(monkeypatch,tmp_path,answers,final_cost,expected):
    from clicomap.dashboard.conversation_history import HistoryStore, new_id
    from clicomap.dashboard.model_implementation import _relative_rows

    config,calls = configure(monkeypatch)
    old = send(send(send(None,COST),FINANCE),'변경 폐수 처리단가 7만원/m³.')
    draft = send(old,'다음 항목에서 변경 폐수 처리단가를 8만원/m³로 바꿔줘.')
    pending = send(draft,'폐수 처리비. 변경 폐수 처리단가를 10% 올려줘.',config=config)
    held = send(pending,answers[0],config=config)
    assert held['input_disambiguation']['refinement']=='compound'
    assert held['fields']==pending['fields'] and held.get('result')==pending.get('result')
    assert len(calls)==1
    assert not held['clarification']['choices']
    if '20%' in answers[0]:
        assert '증감 비율' in held['clarification']['prompt']
    else:
        assert '건물가액' in held['clarification']['prompt']
    owner,thread = new_id(),new_id()
    history = HistoryStore(tmp_path/'history.sqlite3')
    history.save(owner,thread,held,{},held['messages'])
    reopened = history.load(owner,thread)['state']
    assert reopened['input_disambiguation']==held['input_disambiguation']
    for reply in answers[1:-1]:
        reopened = send(reopened,reply,config=config)
        assert reopened['input_disambiguation']==held['input_disambiguation']
    final = send(reopened,answers[-1],config=config)
    assert len(calls)==2
    assert answers[0] in calls[-1]['question']
    assert final['extraction']['ai_updates']==expected
    assert final['result']['document']['trace']['cost']['new_facility']==final_cost
    assert not (final.get('clarification') or final.get('input_disambiguation') or final.get('input_questions'))
    assert len(_relative_rows(final['extraction']['contextual_edits'],final['result']['adapter_request']))==len(expected)
    validate_result(final['result'])
    if 'capital_month' in expected:
        from streamlit.testing.v1 import AppTest

        app = AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.model_implementation import render\n'
                                  'render(st.session_state["state"])')
        app.session_state['state'] = final
        app.run()
        first = next(node.proto.body for node in app.get('html') if 'cw-calculation-record' in node.proto.body)
        assert all(value in first for value in ('3,000,000 원/월 · 입력값 대입','1,200,000 원/월 · 입력값 대입',
            '70,000 원/m³ × 1.1 = 77,000 원/m³','2,310,000 − 1,650,000 = 660,000 원/월','6,510,000 원/월'))


def test_rejected_compound_selection_can_retry_the_same_grounded_inputs(monkeypatch):
    config,calls = configure(monkeypatch)
    old = send(send(send(None,COST),FINANCE),'변경 폐수 처리단가 7만원/m³.')
    draft = send(old,'다음 항목에서 변경 폐수 처리단가를 8만원/m³로 바꿔줘.')
    pending = send(draft,'폐수 처리비. 변경 폐수 처리단가를 10% 올려줘.',config=config)
    real = provider.request_json

    def temporary_error(instruction,payload,schema,**options):
        assert len(payload['source_inputs'])==2
        raise provider.ProviderError('http_rate_limit')

    monkeypatch.setattr(provider,'request_json',temporary_error)
    reply = '보류한 값으로요. 기타 월 운영비는 120만원/월입니다.'
    rejected = send(pending,reply,config=config)
    assert rejected['interpreter']=='llm_rejected'
    assert rejected['fields']==pending['fields'] and rejected.get('result')==pending.get('result')
    assert rejected['input_disambiguation']['refinement']=='retry'
    monkeypatch.setattr(provider,'request_json',real)
    final = send(rejected,'확인한 조건으로 다시 계산해줘.',config=config)
    assert len(calls)==2 and reply in calls[-1]['question']
    assert final['extraction']['ai_updates']=={'new_rate':88000,'other':1200000}
    assert final['result']['document']['trace']['cost']['new_facility']==6340000
    assert not (final.get('clarification') or final.get('input_disambiguation'))


@pytest.mark.parametrize(('draft_reply','revised_reply','rate','other','cost'),[
    ('확정한 값으로요. 건물가액은 4억원입니다. 기타 월 운영비는 120만원/월.',
     '건물가액은 빼고 기타 월 운영비는 130만원/월로 바꿔줘.',77000,1300000,6110000),
    ('확정한 값으로요. 건물가액은 4억원입니다. 기타 월 운영비는 120만원/월.',
     '기타 월 운영비는 130만원/월로 바꿔주고 건물가액은 빼줘.',77000,1300000,6110000),
    ('확정한 값으로요. 건물가액은 4억원입니다. 기타 월 운영비는 120만원/월.',
     '건물가액은 제외해 주고 기타 월 운영비는 130만원/월로 바꿔줘.',77000,1300000,6110000),
    ('확정한 값으로요. 건물가액은 4억원입니다. 기타 월 운영비는 120만원/월.',
     '김제 그대로요. 건물가액은 빼고 계산해줘.',77000,1200000,6010000),
    ('보류한 값으로요. 20% 대신 15% 올려줘. 기타 월 운영비는 120만원/월입니다.',
     '기타 월 운영비는 130만원/월이에요. 인상률은 15%로요.',92000,1300000,6560000),
    ('보류한 값으로요. 20% 대신 15% 올려줘. 기타 월 운영비는 120만원/월입니다.',
     '인상률은 15%로 정정할게요.',92000,1200000,6460000),
])
def test_composed_correction_roles_follow_the_inputs_instead_of_clause_order(monkeypatch,draft_reply,revised_reply,rate,other,cost):
    config,calls = configure(monkeypatch)
    old = send(send(send(None,COST),FINANCE),'변경 폐수 처리단가 7만원/m³.')
    draft = send(old,'다음 항목에서 변경 폐수 처리단가를 8만원/m³로 바꿔줘.')
    pending = send(draft,'폐수 처리비. 변경 폐수 처리단가를 10% 올려줘.',config=config)
    held = send(pending,draft_reply,config=config)
    assert held['input_disambiguation']['route']=='compost_control'
    assert held['result']==pending['result'] and len(calls)==1
    final = send(held,revised_reply,config=config)
    result = final['result']
    expected = {'new_rate':rate,'other':other}
    assert final['extraction']['applied_fields']==final['extraction']['ai_updates']==expected
    assert expected.items()<=result['adapter_request']['fields'].items()
    assert result['document']['trace']['cost']['new_facility']==cost
    assert len(calls)==2 and len(calls[-1]['source_inputs'])==2
    sources = {source['key']:source for source in calls[-1]['source_inputs']}
    if other==1300000:
        assert '130만원/월' in sources['other']['quote']
    assert not (final.get('input_questions') or final.get('clarification') or final.get('input_disambiguation'))
    validate_result(result)


def test_new_policy_cannot_carry_the_previous_policies_draft():
    old = send(send(send(None,COST),FINANCE),'변경 폐수 처리단가 7만원/m³.')
    draft = send(old,'다음 항목에서 변경 폐수 처리단가를 8만원/m³로 바꿔줘.')
    pending = send(draft,'폐수 처리비. 변경 폐수 처리단가를 10% 올려줘.')
    held = send(pending,'확정한 값으로요. 건물가액은 4억원입니다. 기타 월 운영비는 120만원/월.')
    held['input_focus'] = {'fields':['other'],'revision':held['revision']}
    question = '새 질문인데, 부산 강서구에서 항만 육상전력 500kW로 연 800시간 접속할 때 NOx를 얼마나 줄일 수 있나요?'
    switched = send(held,question)
    assert switched['route']=='shore' and switched['fields']['hours']==800
    assert not any(key in switched for key in ('input_questions','input_disambiguation','input_focus','review_draft'))
    assert not any(key in switched['fields'] for key in ('new_rate','other','capital_month'))
    assert any(entry['result']==old['result'] for entry in switched['history'])
    assert held['input_disambiguation']['refinement']=='compound'


def test_labeled_replacement_and_other_value_after_selecting_the_target(monkeypatch):
    config,calls = configure(monkeypatch)
    old = send(send(send(None,COST),FINANCE),'변경 폐수 처리단가 7만원/m³.')
    draft = send(old,'다음 항목에서 기준 폐수 처리단가 6만원/m³, 변경 폐수 처리단가 8만원/m³.')
    pending = send(draft,'폐수 처리비. 단가는 9만원/m³가 맞아요.',config=config)
    wording = '변경 쪽이요. 새 단가는 9만 5천원/m³예요. 기타 월 운영비는 120만원/월이에요.'
    updated = send(pending,wording,config=config)
    assert len(calls)==2 and updated['fields']['rate']==60000
    assert updated['extraction']['applied_fields']=={'new_rate':95000,'other':1200000}
    assert updated['result']['document']['trace']['cost']['new_facility']==6550000
    assert not updated.get('clarification')
    validate_result(updated['result'])


def test_explicit_same_unit_input_can_supply_the_basis_for_a_different_field(monkeypatch):
    from clicomap.dashboard.model_implementation import _relative_rows

    config,calls = configure(monkeypatch)
    old = send(send(send(None,COST),FINANCE),'변경 폐수 처리단가 7만원/m³.')
    draft = send(old,'다음 항목에서 변경 폐수 처리단가를 8만원/m³로 바꿔줘.')
    wording = '폐수 처리비. 이미 확정한 기준 폐수 처리단가에서 변경 폐수 처리단가를 10% 올려줘.'
    updated = send(draft,wording,config=config)
    assert updated['fields']['rate']==55000 and updated['fields']['new_rate']==60500
    delta = updated['result']['document']['trace']['cost']['wastewater_delta']
    assert delta==165000 and not updated.get('clarification')
    [edit] = updated['extraction']['contextual_edits']
    assert edit['before']==55000 and edit['base_field']=='기준 폐수 처리단가(원/m³)'
    row = _relative_rows([edit],updated['result']['adapter_request'])[0]
    assert '기준 폐수 처리단가(원/m³) 55,000 원/m³' in row[0].expression
    assert len(calls)==1
    validate_result(updated['result'])


def test_relative_offset_in_another_policy_uses_the_draft_duration(monkeypatch):
    config,calls = configure(monkeypatch)
    previous = None
    for turn in (INTERVAL,HYD,NUMBERS):
        previous = send(previous,turn,MANURE_REGIONS)
    draft = send(previous,'다음 항목에서 대안 반출 간격 10일.',MANURE_REGIONS)
    updated = send(draft,'반출 간격. 보류한 대안 반출 간격에서 2일 더 늘려줘.',MANURE_REGIONS,config)
    assert updated['fields']['days_a']==14 and table(updated,MANURE_REGIONS)['days_b']==(12,'사용자 입력')
    [edit] = updated['extraction']['contextual_edits']
    assert (edit['base_kind'],edit['before'],edit['after'],edit['operand'])==('deferred',10,12,'2')
    assert len(calls)==1 and updated['result']['document']['trace']['delta']==pytest.approx(-8.27571464)


def test_offset_basis_and_flow_change_resolve_together_in_manure_model(monkeypatch):
    config,calls = configure(monkeypatch)
    previous = None
    for turn in (INTERVAL,HYD,NUMBERS):
        previous = send(previous,turn,MANURE_REGIONS)
    draft = send(previous,'다음 항목에서 대안 반출 간격 10일.',MANURE_REGIONS)
    pending = send(draft,'반출 간격. 대안 반출 간격을 2일 더 늘려줘.',MANURE_REGIONS,config)
    assert '어느 값에 증감량을 적용할까요?' in pending['clarification']['prompt']
    reply = send(pending,'보류한 값으로요. 하루 분뇨 유입량은 5m³/일입니다.',MANURE_REGIONS,config)
    result = reply['result']
    assert reply['fields']['days_a']==14 and reply['fields']['days_b']==12 and reply['fields']['inflow']==5
    assert reply['extraction']['applied_fields']=={'days_b':12,'inflow':5}
    assert len(calls)==2 and result['document']['trace']['arms']['days_a']['volume']==70
    assert result['document']['trace']['arms']['days_b']['volume']==60
    validate_result(result)


def test_resumed_manure_changes_skip_only_the_unmapped_clause(monkeypatch):
    config,calls = configure(monkeypatch)
    previous = None
    for turn in (INTERVAL,HYD,NUMBERS):
        previous = send(previous,turn,MANURE_REGIONS)
    draft = send(previous,'다음 항목에서 대안 반출 간격 10일.',MANURE_REGIONS)
    pending = send(draft,'반출 간격. 대안 반출 간격을 2일 더 늘려줘.',MANURE_REGIONS,config)
    reply = '보류한 값으로요. 공사비는 3억원입니다. 하루 분뇨 유입량은 5m³/일입니다. 인원은 2명입니다.'
    held = send(pending,reply,MANURE_REGIONS,config)
    assert '공사비' in held['clarification']['prompt']
    assert held['fields']==pending['fields'] and held['result']==pending['result']
    after_one = send(held,'공사비는 빼고 계산해줘.',MANURE_REGIONS,config)
    assert '인원' in after_one['clarification']['prompt'] and after_one['fields']==pending['fields']
    after_two = send(after_one,'인원도 제외해줘.',MANURE_REGIONS,config)
    assert not after_two.get('clarification')
    assert len(calls)==2 and after_two['extraction']['ai_updates']=={'days_b':12,'inflow':5}
    arms = after_two['result']['document']['trace']['arms']
    assert (arms['days_a']['volume'],arms['days_b']['volume'])==(70,60)
    validate_result(after_two['result'])


@pytest.mark.parametrize('cubic_meters',['m³','m3','㎥'])
def test_manure_unit_repair_keeps_capacity_and_staged_schedule(monkeypatch,cubic_meters):
    config,calls = configure(monkeypatch)
    previous = None
    for turn in (INTERVAL,HYD,NUMBERS):
        previous = send(previous,turn,MANURE_REGIONS)
    draft = send(previous,'다음 항목에서 대안 반출 간격 10일.',MANURE_REGIONS)
    pending = send(draft,'반출 간격. 대안 반출 간격을 2일 더 늘려줘.',MANURE_REGIONS,config)
    held = send(pending,'보류한 값으로요. 하루 분뇨 유입량은 4.5kg/일입니다.',MANURE_REGIONS,config)
    assert held['input_disambiguation']['refinement']=='value'
    assert held['result']==pending['result'] and len(calls)==1
    reply = f'하루 분뇨 유입량은 4.5{cubic_meters}/일입니다. 유효 저장용량은 80{cubic_meters}입니다.'
    final = send(held,reply,MANURE_REGIONS,config)
    assert final['extraction']['ai_updates']=={'days_b':12,'inflow':4.5,'capacity':80}
    assert len(calls)==2 and not final.get('clarification')
    arms = final['result']['document']['trace']['arms']
    assert (arms['days_a']['volume'],arms['days_b']['volume'])==(63,54)
    validate_result(final['result'])


@pytest.mark.parametrize('inline',[False,True])
def test_skip_last_unidentified_review_preserves_new_input_until_a_view_is_set(monkeypatch,inline):
    config,calls = configure(monkeypatch)
    base = send(send(None,COST),FINANCE)
    previous = send(base,'농가 부담을 먼저 보여주세요. 그다음 전에 궁금했던 다른 효과도 보여주세요. 농가 월 회피비용 75만원/월.')
    request = ('그 검토를 건너뛰고, 다음부터 보죠. '
               + ('전후 관측부터 보고 싶어요. ' if inline else '') + '이전 퇴비 수분율 55%.')
    skipped = send(previous,request,config=config)
    assert '건너뛰었습니다' in skipped['messages'][-1]['content'] and not skipped.get('purpose_remaining')
    if inline:
        resolved = skipped
    else:
        assert skipped['result']==previous['result'] and not calls
        assert skipped['review_draft']['inputs']=='이전 퇴비 수분율 55%.'
        resolved = send(skipped,'전후 관측',config=config)
    assert resolved['fields']['mode']=='evidence' and resolved['fields']['a_w']==55
    assert resolved['clarification']['field']=='b_w' and not resolved.get('review_draft')
    assert {item['key'] for item in calls[0]['source_inputs']}=={'mode','a_w'}


def test_skip_only_the_unidentified_slot_and_read_order_after_the_verb(monkeypatch):
    config,_=configure(monkeypatch)
    previous=send(send(send(None,COST),FINANCE),
                  '농가 부담을 먼저 보여주세요. 그다음 전에 궁금했던 다른 효과도 보여주세요. '
                  '마지막으로 전후 관측을 검토해줘. 변경 폐수 처리단가 7만원/m³. 농가 월 회피비용 75만원/월.')
    skipped=send(previous,'그 검토는 건너뛰고 나머지부터 보여줘.',config=config)
    assert skipped['fields']['mode']=='evidence' and skipped['fields']['new_rate']==70000
    assert not skipped.get('purpose_remaining')
    assert skipped['clarification']['field']=='a_w'
    ordered=send(previous,'이제 전후 관측 먼저 보여주고 폐수 비용은 그다음에.',config=config)
    assert ordered['fields']['mode']=='evidence' and ordered['purpose_order']==['wastewater']
    assert ordered['clarification']['field']=='a_w'


def test_completed_first_view_offers_second_after_reopening_without_reentering_inputs(monkeypatch,tmp_path):
    from clicomap.dashboard.conversation_history import HistoryStore, new_id

    config,calls = configure(monkeypatch)
    state = send(send(None,COST),FINANCE)
    wording = ('이제 농가 부담부터 보고 싶어요. 폐수 처리비도 따로 비교해줘. '
               '기타 월 운영비를 20% 올려주세요. 변경 폐수 처리단가 70000원/m³.')
    held = send(state,wording,config=config)
    first = send(held,COMPOST_PURPOSES['incidence'],config=config)
    assert first['clarification']['field']=='avoided'
    assert first['purpose_queue']=={'wastewater':COMPOST_PURPOSES['wastewater']}
    complete = send(first,'농가 월 회피비용 75만원/월입니다.',config=config)
    assert complete['purpose_kind']=='next' and not complete.get('view_request')
    assert complete['clarification']['choices']==[COMPOST_PURPOSES['wastewater']]
    assert complete['result']['adapter_request']['pending'] is None
    assert complete['result']['document']['trace']['cost']['facility']==5350000
    path = tmp_path/'history.sqlite3'
    owner,thread = new_id(),new_id()
    HistoryStore(path).save(owner,thread,complete,{},complete['messages'])
    reopened = HistoryStore(path).load(owner,thread)['state']
    second = send(reopened,'다음 검토',config=config)
    assert second['extraction']['interpreter']=='compatible_llm' and len(calls)==4
    assert second['fields']['mode']=='wastewater'
    assert not (second.get('purpose_queue') or second.get('clarification'))
    assert table(second)['other']==(1200000,'사용자 입력')
    assert second['result']['document']['trace']['cost']['wastewater_delta']==450000
    assert any(record['result']==complete['result'] for record in second['history'])
    validate_result(second['result'])


def test_field_confirmation_preserves_a_pending_choice_between_views(monkeypatch):
    config,calls = configure(monkeypatch)
    state = send(send(None,COST),FINANCE)
    wording = '이제 농가 부담부터 보고 싶어요. 폐수 처리비도 따로 비교해줘. 운영비를 20% 올려주세요. 기준 폐수 처리단가는 6만 원/m³입니다.'
    held = send(state,wording,config=config)
    assert held['extraction']['applied_fields']=={'rate':60000}
    held = send(held,'기타 월 운영비',config=config)
    assert held['fields']['other']==1200000 and held['fields']['rate']==60000
    assert held['clarification']['choices']==[COMPOST_PURPOSES['incidence'],COMPOST_PURPOSES['wastewater']]
    changed = send(held,COMPOST_PURPOSES['incidence'],config=config)
    assert changed['clarification']['field']=='avoided' and len(calls)==3
    assert changed['result']['document']['trace']['cost']['facility']==5500000


def test_saved_partial_analysis_can_resume_the_value_and_purpose_choices(monkeypatch, tmp_path):
    from clicomap.dashboard.conversation_history import HistoryStore, new_id

    config,_ = configure(monkeypatch)
    initial = send(send(None,COST),FINANCE)
    wording = '이제 농가 부담부터 보고 싶어요. 폐수 처리비도 따로 비교해줘. 운영비를 20% 올려주세요. 기준 폐수 처리단가는 6만 원/m³입니다.'
    state = send(initial,wording,config=config)
    db = tmp_path/'history.sqlite3'
    owner,thread = new_id(),new_id()
    HistoryStore(db).save(owner,thread,state,{},state['messages'])
    reopened = HistoryStore(db)
    latest = reopened.analyses(owner)[0]
    for saved in (reopened.load(owner,thread),reopened.load(owner,latest['id'],analysis=True)):
        held = saved['state']
        assert held['input_questions'] and len(held['purpose_options'])==2
        assert table(held)['other'][1]=='재확인 필요'
        confirmed = send(held,'기타 월 운영비',config=config)
        assert confirmed['clarification']['choices']==[COMPOST_PURPOSES['incidence'],COMPOST_PURPOSES['wastewater']]
        result = send(confirmed,COMPOST_PURPOSES['incidence'],config=config)
        assert result['result']['document']['trace']['cost']['facility']==5500000
        assert result['clarification']['field']=='avoided'


def test_manure_purpose_and_two_distinct_share_updates(monkeypatch):
    config,calls = configure(monkeypatch)
    state = send(send(send(None,INTERVAL,MANURE_REGIONS),HYD,MANURE_REGIONS),NUMBERS,MANURE_REGIONS)
    wording = '이제 단계별로 보여주세요. 현재 덮개 상대 손실계수를 10%p 낮추고 운반 TAN 손실률을 5%로 바꿔주세요.'
    changed = send(state,wording,MANURE_REGIONS,config)
    assert len(calls)==1
    assert changed['extraction']['applied_fields']=={'mode':'stages','current':55,'haul_loss':5}
    assert table(changed,MANURE_REGIONS)['current']==(55,'사용자 입력')
    assert table(changed,MANURE_REGIONS)['haul_loss']==(5,'사용자 입력')
    assert changed['clarification']['field']=='barn_tan'
    assert changed['extraction']['contextual_edits'][0]['operation']=='points'
    validate_result(changed['result'])


def test_alley_purpose_and_cost_change_reuse_existing_pollutant_values(monkeypatch):
    config,calls = configure(monkeypatch)
    state = None
    for turn in (ALLEY_BUDGET,ALLEY_AMOUNTS,ALLEY_CAP,ALLEY_SAME):
        state = send(state,turn,ALLEY_REGIONS)
    wording = '이제 물질별 성과부터 보고 싶어요. 인쇄 비용을 10% 내려주세요. 조리 개선 첫해 비용 5천만원.'
    changed = send(state,wording,ALLEY_REGIONS,config)
    assert len(calls)==1
    assert changed['extraction']['applied_fields']=={'mode':'indicators','print_cost':40500000,'cook_cost':50000000}
    assert table(changed,ALLEY_REGIONS)['print_voc']==(100,'사용자 입력')
    assert table(changed,ALLEY_REGIONS)['cook_pm']==(30,'사용자 입력')
    assert not changed['clarification']
    validate_result(changed['result'])


def test_explicit_baseline_price_takes_precedence_over_the_pending_alternative():
    state = send(send(None,COST),FINANCE)
    assert state['clarification']['field']=='new_rate'
    question = '기준 폐수는 세제곱미터당 6만 원, 변경 후에는 세제곱미터당 7만 원입니다.'
    state = send(state,question)
    assert state['fields']['rate']==60000 and state['fields']['new_rate']==70000
    assert not state.get('clarification')
    assert state['result']['document']['trace']['cost']['wastewater_delta']==300000


def test_change_of_alley_clears_old_measurements_only():
    state = send(send(send(None,WIND,ALLEY_REGIONS),WIND_VALUES,ALLEY_REGIONS),WIND_CONFIRM,ALLEY_REGIONS)
    sealed = state['result']
    changed = send(state,'이제 옆 골목의 바람이 잠잠한 저녁과 주간을 비교해줘. 저풍속 기준은 0.8m/s 미만으로 봐줘.',ALLEY_REGIONS)
    assert changed['fields']['wind_cut']==.8 and changed['fields']['wind_inclusive'] is False
    assert not changed['fields'].keys() & {'day_street','day_background','evening_street','evening_background','wind_pair'}
    assert changed['clarification']['field']=='day_wind'
    assert any(item['result']==sealed for item in changed['history'])

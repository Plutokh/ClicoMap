import json

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.shore_load_question import ELECTRIC, GRID_MENU, USE_AVAILABLE
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.calculation_record import build


RESOURCES = {'regions': [{'code':'31170','name':'울산광역시 동구'}]}
INTRO = '울산 동구입니다. 선박 보조엔진 평균 부하가 450kW이고 접속 부두에서 연 1,100시간 전기를 쓸 수 있습니다. '
FULL = INTRO+'보조엔진을 모두 끄고 육상전력을 쓰면 전기 사용량과 NOx를 얼마나 줄이나요?'
PARTIAL = INTRO+'일부 선박이 냉동화물 때문에 보조엔진을 20% 계속 돌리면 순감축이 달라지나요?'
GRID = INTRO+'전력 공급의 간접 배출을 추정하려면 어느 지역 발전계수를 써야 하나요?'
SEPARATE = INTRO+'항만 주변 직접배출 감소와 전력 생산의 순배출을 따로 계산해주세요.'
FACTORS = '보조엔진 전기 생산 기준 NOx 계수 8g/kWh, 소비단 전력 NOx 계수 1.5kg/MWh입니다.'


def ask(text, previous=None, **kwargs):
    return respond(previous,text,RESOURCES,today='2026-11-22',**kwargs)


def run(*turns):
    state = None
    for turn in turns:
        state = ask(turn,state)
    return state


def test_available_hours_have_a_separate_field_and_safe_contextual_reclassification():
    start = ask(FULL)
    assert start['route']=='shore_load'
    assert start['fields']['possible_hours']==1100 and 'hours' not in start['fields']
    assert start['clarification']['choices']==[USE_AVAILABLE]
    inputs, equations, outputs = build(start['result'])
    assert '1,100 시간/년' in inputs[0].expression
    assert equations[0].label=='수치 계산 보류' and '확인하면' in outputs[0].expression
    before = ask('접속시간은 실제 접속한 시간만 합친 게 아니라 가능한 시간이었어요.',start)
    assert 'hours' not in before['fields'] and before['result']['document']['results']=={}
    actual = ask('접속시간은 이미 실제 접속한 시간만 합친 거예요.',start)
    assert actual['fields']['hours']==1100 and actual['fields']['hours_basis']=='actual'
    assert 'possible_hours' not in actual['fields'] and actual['fields']['hours_annual']
    assert '축출력' in actual['clarification']['prompt']


@pytest.mark.parametrize('confirmation', [
    '접속시간은 이미 실제 접속한 시간만 합친 거예요.',
    '아까 1,100시간은 실제로 육상전력을 연결한 시간의 연간 합계예요.',
    '앞서 말한 1,100시간은 접속 기록의 연간 합계입니다.',
])
def test_measured_confirmation_replaces_the_same_prior_scenario(confirmation):
    previous = run(FULL,USE_AVAILABLE,ELECTRIC,FACTORS)
    updated = ask(confirmation,previous)
    assert updated['route']=='shore_load' and not updated['clarification']
    assert updated['fields']['hours_basis']=='actual' and updated['fields']['hours_annual']
    assert not {'possible_hours','possible_hours_annual','use_all_possible'}&updated['fields'].keys()
    assert updated['result']['document']['results']==previous['result']['document']['results']
    assert any(row.expression=='1,100시간/년 · 실제라고 입력' for row in build(updated['result'])[0])
    assert previous['fields']['hours_basis']=='scenario'
    conflict = ask('아까 700시간은 접속 기록의 연간 합계예요.',previous)
    assert '새로 적용할 실제 접속시간' in conflict['clarification']['prompt']
    assert conflict['result']==previous['result']


def test_measured_connection_can_open_a_calculation_and_be_edited_without_changing_its_scope():
    lead = ('울산 동구 선박의 평균 선내 전기부하 450kW, 연간 실제 육상전력 접속시간 800시간입니다. '
            '보조엔진을 모두 끕니다. 육상전력 사용량과 NOx를 알려줘.')
    before = run(lead,FACTORS)
    assert before['route']=='shore_load' and before['fields']['hours_annual']
    assert before['result']['document']['results']==dict(energy=360_000,onsite=2880,grid=540,net=2340)
    changed = ask('실제로 육상전력을 연결한 시간은 연간 900시간이에요.',before)
    assert changed['fields']['hours_annual'] and changed['fields']['load']==450
    assert changed['result']['document']['results']==dict(energy=405_000,onsite=3240,grid=607.5,net=2632.5)
    assert ask('연간 실측 접속시간 850시간이에요.',changed)['fields']['hours']==850


@pytest.mark.parametrize('share', [
    '이제 야간 냉동화물 때문에 선내 전기 수요의 20%를 보조 엔진이 공급합니다.',
    '선내 소비전력의 20%는 보조엔진으로 공급하고 나머지는 육상에서 가져옵니다.',
    '보조엔진이 선내 전력 수요의 20%를 담당합니다.',
    '20%만 보조엔진에서 전기를 공급하는 것으로 바꿔줘.',
])
def test_auxiliary_share_edits_recalculate_without_overwriting_berth_hours(share):
    before = run(FULL,'실제 접속시간은 연 800시간입니다.',ELECTRIC,FACTORS)
    updated = ask(share,before)
    if '만 보조엔진에서' in share:
        assert '전기수요 중' in updated['clarification']['prompt']
        assert updated['result']['document']['results']=={}
        updated = ask('전체 선내 소비 전력량의 비중이에요.',updated)
    assert updated['fields']['hours']==800 and updated['fields']['retained']==20
    assert updated['result']['document']['results']==dict(energy=288_000,onsite=2304,grid=432,net=1872)
    assert '450 × 800 × (1−20/100) = 288,000 kWh' in {row.expression for row in build(updated['result'])[1]}


def test_planned_and_actual_hours_have_different_labels_and_annual_periods_cannot_mix():
    scenario = run(FULL,USE_AVAILABLE,ELECTRIC,FACTORS)
    assert scenario['fields']['use_all_possible']
    assert '가능시간 전체' in scenario['result']['summary']
    assert scenario['result']['document']['results']['energy']==495_000
    cleared = ask('접속 가능시간을 연 900시간으로 바꿔줘.',scenario)
    assert not {'hours','hours_basis','use_all_possible'}&cleared['fields'].keys()
    assert '900시간' in cleared['result']['summary']
    planned = ask('실제 접속시간은 700시간이라고 가정합니다.',cleared)
    assert planned['fields']['hours_basis']=='scenario' and not planned['fields'].get('use_all_possible')
    assert planned['result']['document']['results']['energy']==315_000
    assert '계획한 접속시간' in planned['result']['summary']
    monthly = ask('지난달 실제 접속시간은 50시간입니다.',planned)
    assert monthly['result']==planned['result'] and '같은 연간 집계' in monthly['clarification']['prompt']
    over = ask('실제 접속시간 1,000시간입니다.',planned)
    assert over['result']==planned['result'] and '가능시간 이하' in over['clarification']['prompt']
    packet = to_question(checklist(planned,RESOURCES['regions']),{'hours':0})
    zero = ask(packet,planned)
    assert zero['fields']['hours_basis']=='actual' and zero['fields']['hours_annual']
    assert set(zero['result']['document']['results'].values())=={0}


def test_partial_generation_changes_only_when_share_refers_to_electricity():
    unclear = ask(PARTIAL)
    assert unclear['fields']['retained_pending_pct']==20 and 'retained' not in unclear['fields']
    assert '선박 수, 가동시간, 정격 부하' in unclear['clarification']['prompt']
    hours_share = ask('20%는 가동시간의 비율입니다.',unclear)
    assert 'retained' not in hours_share['fields'] and hours_share['result']['document']['results']=={}
    assert hours_share['fields']['possible_hours']==1100
    result = run(PARTIAL,'전체 선내 전기수요 비중입니다.','실제 접속시간은 연 800시간입니다.',ELECTRIC,FACTORS)['result']
    assert result['document']['results']==dict(energy=288_000,onsite=2304,grid=432,net=1872)
    assert result['document']['full_replacement']==dict(energy=360_000,net=2340,difference=468)
    inputs, equations, outputs=build(result)
    assert any(row.expression=='1.5 kg/MWh = 1.5 g/kWh' for row in inputs)
    assert '450 × 800 × (1−20/100) = 288,000 kWh' in {row.expression for row in equations}
    assert '2,340 − 1,872 = 468 kg' in {row.expression for row in equations}
    assert [row.expression for row in outputs]==['288,000 kWh','2,304 kg','432 kg','1,872 kg','468 kg']
    validate_result(json.loads(exports(result)['json']))


def test_supporting_evidence_and_supply_emissions_are_distinct_before_calculation():
    guide = ask(GRID)
    assert '같은 기간 소비단' in guide['result']['summary'] and '시간대별 한계배출' in guide['result']['summary']
    assert guide['clarification']['choices']==[USE_AVAILABLE,GRID_MENU]
    assert 'P1016C86' in exports(guide['result'])['html']
    chosen = ask('2025년 신보령 공개 NOx 원단위를 대용값으로 적용',guide)['result']
    assert not chosen['document']['results'] and chosen['document']['grid_reference']['plant']=='신보령'
    assert any('신보령' in row['label'] and '대용값' in row['basis'] for row in chosen['inputs'])
    split = ask(SEPARATE)
    assert split['fields']['separate_emissions'] and '두 값의 차이' in split['result']['summary']
    assert not split['result']['document']['results'] and 'grid_reference' not in split['fields']
    independent = run(SEPARATE,'실제 접속시간 800시간입니다.',ELECTRIC,'보조엔진을 모두 끕니다.',
                      '소비단 전력 NOx 계수 1.5kg/MWh입니다.')
    assert independent['result']['document']['results']==dict(energy=360_000,grid=540)
    final = ask('보조엔진 전기 생산 기준 NOx 계수 8g/kWh입니다.',independent)
    assert final['result']['document']['results']==dict(energy=360_000,onsite=2880,grid=540,net=2340)


def test_switch_to_total_berth_hours_does_not_carry_an_actual_connection_total():
    result = run(FULL,'실제 접속시간은 연 800시간입니다.',ELECTRIC)
    changed = ask('접안시간 대비 접속률 60%를 적용해 주세요.',result)
    assert changed['fields']['connection_rate_pct']==60 and changed['fields']['demand_mode']
    assert not {'hours','hours_annual','possible_hours','availability_review'}&changed['fields'].keys()
    assert '접안 중 전력 사용시간' in changed['clarification']['prompt']
    total = ask('접안 중 전력 사용시간 1,200시간이며 보조엔진을 모두 끕니다.',changed)
    assert total['result']['document']['connected_hours']==720
    assert total['result']['document']['results']['energy']==324_000
    uncertain = ask('실제 접속시간은 800시간인지 확인할 수 있나요?',ask(FULL))
    assert 'hours' not in uncertain['fields']


def test_current_turn_ai_selection_does_not_apply_a_missing_time_or_ratio(monkeypatch):
    calls = []

    def confirm(instructions,payload,schema,**options):
        calls.append(payload)
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',confirm)
    options = dict(use_llm=True,config=object())
    start = ask(PARTIAL,**options)
    actual = ask('실제 접속시간은 연 800시간입니다.',start,**options)
    assert actual['interpreter']==actual['extraction']['interpreter']=='compatible_llm'
    assert set(actual['extraction']['applied_fields'])=={'hours','hours_annual','hours_basis'}
    assert not any('1100' in str(row) for row in calls[-1]['source_inputs'])

    def reject(*args,**kwargs):
        raise provider.ProviderError('timeout')

    monkeypatch.setattr(provider,'request_json',reject)
    rejected = ask('전체 선내 전기수요 비중입니다.',actual,**options)
    assert rejected['interpreter']==rejected['extraction']['interpreter']=='llm_rejected'
    assert rejected['fields']==actual['fields'] and rejected['result']==actual['result']


@pytest.mark.parametrize('wording',[
    '전기부하 기준이고 실제 접속 합계도 950시간으로 바꿔줘.',
    '그 수치는 전기수요이고 연간 실제 접속시간은 950시간입니다.',
    '축출력이 아니고 전기 부하입니다. 접속 기록은 연간 950시간으로 바꿔줘.',
    '실제 접속시간은 950시간이고 전기부하 기준이에요.',
])
def test_load_confirmation_and_new_actual_time_are_independently_grounded(wording,monkeypatch):
    def confirm(instructions,payload,schema,**options):
        rows=payload['source_inputs']
        assert all(row['quote'] in wording for row in rows)
        return {'input_ids':[row['id'] for row in rows]}

    monkeypatch.setattr(provider,'request_json',confirm)
    before=run(FULL,USE_AVAILABLE,FACTORS)
    updated=ask(wording,before,use_llm=True,config=object())
    assert updated['interpreter']=='compatible_llm' and not updated['clarification']
    assert {'load_basis','hours','hours_basis'}<=updated['extraction']['applied_fields'].keys()
    assert updated['fields']['load_basis']=='electric' and updated['fields']['hours_annual']
    assert updated['result']['document']['results']==dict(energy=427500,onsite=3420,grid=641.25,net=2778.75)
    inputs, equations, outputs=build(updated['result'])
    assert any(row.expression=='950시간/년 · 실제라고 입력' for row in inputs)
    assert any(row.expression=='450 × 950 × (1−0/100) = 427,500 kWh' for row in equations)
    assert any(row.expression=='427,500 kWh' for row in outputs)


def test_question_about_basis_and_followup_efficiency_do_not_overwrite_role():
    before=run(FULL,USE_AVAILABLE,FACTORS)
    held=ask('전기부하 기준이 맞는지 확인하고 실제 접속시간을 950시간으로 바꿔줘.',before)
    assert 'load_basis' not in held['fields'] and not held['result']['document']['results']
    assert held['fields']['hours']==950 and held['fields']['hours_basis']=='actual'
    shaft=ask('축출력 기준입니다. 발전효율 90%예요.',held)
    assert shaft['fields']['load_basis']=='shaft' and not shaft['clarification']
    inputs, equations, outputs = build(shaft['result'])
    assert any(row.expression=='450 × 90% = 405 kW' for row in equations)
    assert any(row.expression=='405 × 950 × (1−0/100) = 384,750 kWh' for row in equations)
    adjusted=ask('실제 접속 합계는 900시간으로 바꿔줘.',shaft)
    assert adjusted['fields']['hours_annual'] and adjusted['fields']['hours']==900
    monthly=ask('지난달 접속 기록은 55시간입니다.',adjusted)
    assert monthly['result']==adjusted['result'] and '같은 연간 집계' in monthly['clarification']['prompt']

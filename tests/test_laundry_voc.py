from copy import deepcopy

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.grounded_reply import applied_ai_inputs
from clicomap.dashboard.policy_workbench import context_facts
from clicomap.reporting.calculation_record import build as record
from clicomap.reporting.conversation import exports
from clicomap.reporting.model_implementation import METHODS


REGIONS = {'regions': [{'name': '대구광역시 중구', 'code': '27110'}, {'name': '전라북도 익산시', 'code': '45140'}]}
TOPIC = '대구 중구입니다. 상가의 세탁소에 폐용제 회수기와 밀폐형 세탁기 보조를 검토합니다. '
MATERIAL = TOPIC+'대안 장비의 연간 용제 사용량이 600L에서 350L로 바뀔 때 VOC 물질수지를 보여주세요.'
OPERATION = TOPIC+'회수기 운전을 점주 절반만 매일 유지하면 지원 규모가 같아도 효과가 얼마나 달라져요?'
EVIDENCE = TOPIC+'대기 측정치 없이 구매량만 있을 때 보고할 수 있는 결과는 어디까지인가요?'
COST = TOPIC+'사업비 중 기기 보조와 회수 폐용제 처리비를 나눠주세요.'
CONTENT = '함유량은 기존과 대안 모두 300g/L입니다.'
AIR = '기존 공기 방출분율 70%, 대안 추가 회수 전 공기 방출분율 70%, 가동 부분 추가 회수율 50%.'
EXPENSE = ('일체형세탁기 4대, 일체형세탁기 대당 보조금 2천만원, 회수건조기 16대, '
           '회수건조기 대당 보조금 500만원, 연간 외부 위탁 폐용제량 300kg/년, 폐용제 처리 단가 1200원/kg.')


def send(message, state=None, **kwargs):
    return respond(state, message, REGIONS, today='2026-11-12', **kwargs)


def values(result):
    return {row['label']: row['value'] for row in result['metrics']}


@pytest.mark.parametrize(('question','pending'), [(MATERIAL,'base_content'), (OPERATION,'working_share'),
                                                  (EVIDENCE,'base_purchase_l'), (COST,'washer_count')])
def test_policy_questions_ask_for_relevant_evidence(question, pending):
    state = send(question)
    assert state['route'] == 'laundry_voc'
    assert state['fields']['region'] == '27110'
    assert state['clarification']['field'] == pending


def test_material_edit_changes_one_side_and_keeps_previous_inputs():
    start = send(CONTENT, send(MATERIAL))
    assert values(start['result']) == {'기준 용제 함유 VOC': 180, '대안 용제 함유 VOC': 105, '함유 VOC 감소': 75}
    edit = send('대안 용제 사용량을 350L에서 420L로 올려줘.', start)
    assert edit['fields']['base_l'] == 600
    assert values(edit['result'])['대안 용제 함유 VOC'] == 126
    assert edit['fields']['policy_content'] == 300
    assert '600 × 300 ÷ 1,000 = 180 kg/년' in [row.expression for row in record(edit['result'])[1]]
    ambiguous = send('420L에서 315L로 바꿔줘.', edit)
    assert ambiguous['result'] == edit['result']
    assert '어느 쪽' in ambiguous['messages'][-1]['content']


def test_operation_weights_emissions_potential_instead_of_site_count():
    state = send(OPERATION)
    assert 'working_share' not in state['fields']
    state = send('50%예요.', state)
    state = send('기준 용제 사용량 600L, 대안 용제 사용량 350L.', state)
    state = send(CONTENT, state)
    state = send(AIR, state)
    assert not state['clarification']
    work = state['result']['document']['trace']
    assert (work['mix'],work['always'],work['gap'],work['reduction']) == (55.125,36.75,18.375,70.875)
    adjusted = send('회수기 가동 비중을 75%로 바꿔줘.', state)
    assert adjusted['result']['document']['trace']['mix'] == 45.9375
    bad = send('회수기 가동 비중 110%', adjusted)
    assert bad['fields']['working_share'] == 75
    assert bad['result'] == adjusted['result']


def test_shared_followup_distinguishes_percent_and_percentage_points():
    state = send(OPERATION)
    state = send('회수기 가동 비중 50%, 대안 용제 사용량 350L, 대안 함유량 300g/L.', state)
    state = send('대안 추가 회수 전 공기 방출분율 70%, 가동 부분 추가 회수율 50%.', state)
    state = send('회수기 가동 비중을 20%p 높여줘.', state)
    assert state['fields']['working_share'] == 70
    assert state['extraction']['contextual_edit']['operation'] == 'points'
    assert values(state['result'])['입력 가동 몫의 공기 방출 추정'] == pytest.approx(47.775)
    state = send('회수기 가동 비중을 5퍼센트포인트 낮춰줘.', state)
    assert state['fields']['working_share'] == 65
    state = send('회수기 가동 비중을 20% 낮춰줘.', state)
    assert state['fields']['working_share'] == 52


def test_purchase_basis_does_not_modify_use_or_estimate_air():
    state = send(EVIDENCE)
    state = send('기준 연간 용제 구매량 600L/년, 대안 연간 용제 구매량 350L/년.', state)
    state = send(CONTENT, state)
    assert '기준 구매 제품 함유 VOC' in values(state['result'])
    assert not any(key.endswith('_air') or key in ('base_l','policy_l') for key in state['fields'])
    assert state['result']['document']['trace']['air'] == {'base':None,'policy':None}
    applied=record(state['result'])[0]
    assert [(row.label,row.expression.rsplit(' · ',1)[-1]) for row in applied if '용제 구매량' in row.label]==[
        ('기준 용제 구매량','600 L/년'),('대안 용제 구매량','350 L/년')]
    state = send('함유 VOC 비교 물질수지 다시 보여줘.',state)
    assert state['clarification']['field'] == 'base_l'


def test_cost_public_context_and_replay_export():
    state = send(EXPENSE, send(COST))
    result = state['result']
    assert values(result)['장비 일회 보조금 합계'] == 160000000
    assert values(result)['외부 위탁 폐용제 연간 처리비'] == 360000
    assert context_facts(state, REGIONS['regions'])
    validate_result(result)
    inputs, equations, shown = record(result)
    assert len(inputs)==len(equations)==len(shown)==4
    assert inputs[0].expression=='일체형세탁기 80,000,000 원 · 회수건조기 80,000,000 원'
    assert '80,000,000 + 80,000,000 = 160,000,000 원' == equations[0].expression
    assert '300 × 1,200 = 360,000 원/년' == equations[1].expression
    assert 'laundry_voc' in METHODS
    published = send('서울 공개 사례도 보여줘.', state)['result']
    assert values(published)['공개 추정 감축'] == 12781
    assert values(published)['회수건조기 지원 상한'] == 14000000
    assert all('공개' in row['basis'] for row in published['metrics'])
    tampered = deepcopy(result)
    tampered['metrics'][0]['value'] += 1
    with pytest.raises(ValueError, match='일치'):
        validate_result(tampered)
    files = exports(result)
    assert len(files) == 3
    assert '계산 기록' in str(files)


def test_cost_breakdown_keeps_one_time_payers_and_annual_actual_cost_separate():
    state = send('대구 중구 세탁소 VOC 설비 지원의 시비, 자부담, 실제 운영비를 각각 보여주세요.')
    assert state['route'] == 'laundry_voc' and state['clarification']['field'] == 'city_capital'
    state = send('시비 2천만원, 점주 자부담 8백만원, 실제 운영비 320만원.', state)
    assert state['clarification']['field'] == 'annual_operation'
    assert '같은 사업의 연간 운영비' not in values(state['result'])
    state = send('연간 실제 운영비 320만원.', state)
    edited = send('장비 자부담만 500만원으로 바꾸고, 나머지는 유지해 주세요.', state)
    assert not edited['clarification']
    assert values(edited['result']) == {
        '장비 설치에 쓰는 시비': 20_000_000, '장비 설치 자부담': 5_000_000,
        '같은 사업의 연간 운영비': 3_200_000,
    }
    validate_result(edited['result'])


def test_provider_confirms_the_full_original_edit_and_never_silently_applies_a_subset(monkeypatch):
    class Config:
        pass

    config = Config()
    def yes(system, payload, schema, **kwargs):
        assert all(row['quote'] in payload['question'] for row in payload['source_inputs'])
        return {'input_ids': [row['id'] for row in payload['source_inputs']]}
    monkeypatch.setattr(provider, 'request_json', yes)
    state = send(MATERIAL, use_llm=True, config=config)
    state = send(CONTENT, state, use_llm=True, config=config)
    assert applied_ai_inputs(state) == 2
    assert state['extraction']['applied_fields'] == {'base_content':300,'policy_content':300}
    monkeypatch.setattr(provider, 'request_json', lambda *args,**kwargs: {'input_ids':[]})
    revised = send('함유량은 기존과 대안 모두 260g/L입니다.', state, use_llm=True, config=config)
    assert revised['interpreter'] == 'llm_rejected'
    assert revised['result'] == state['result']


def test_generic_stall_question_does_not_assume_electrical_infeed_vs_battery():
    query = '익산시에서 노점 주변 매연을 줄이기 위해 전기 조리로 전환하면 가게 비용도 확인할 수 있어요?'
    state = send(query)
    assert state['route'] != 'market_electrification'
    assert '배터리 임차' not in state['messages'][-1]['content']


@pytest.mark.parametrize('question', [
    '수원시에서 도시 전체 오존을 낮추려면 세탁소 VOC부터 줄이는 게 맞나요?',
    '경기 안산시입니다. 한 해 예산에서 차량·세탁소·공장 지원을 나눕니다. 두 곳의 공장 설비가 늦어질 경우 1년 내 최소 목표가 무너지나요?',
    '경기 부천시입니다. 세탁소 VOC 저감설비 보조의 자부담을 낮추는 안을 검토합니다. 시비 고정에서 보조율 60%와 80%의 지원 가능한 가게 수를 비교해주세요.',
])
def test_laundry_is_not_selected_when_only_one_of_several_sources(question):
    assert send(question)['route'] != 'laundry_voc'

"""The fixed share bound needs fiscal terms, without a regional emissions lookup."""

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond


QUESTION = ('충남 천안시입니다. 공장 저감 설비 총사업비를 국가 50%, 시 30%, 업체 20%로 분담합니다. '
            '시비 3억원으로 전체 사업비가 최대 얼마인지 계산해주세요.')
REGIONS = [{'code': '44131', 'name': '충청남도 천안시 동남구'}, {'code': '44133', 'name': '충청남도 천안시 서북구'}]


def ask(text, previous=None, config=None):
    return respond(previous, text, {'regions': REGIONS}, today='2026-11-12', use_llm=bool(config), config=config)


def answer(state):
    return state['messages'][-1]['content']


def test_declared_shares_and_payer_cap_compute_without_selecting_a_district():
    state = ask(QUESTION)
    assert '**분담 대상 총사업비 상한은 1,000,000,000원입니다.**' in answer(state)
    assert '시비 · 사용 가능한 금액 300,000,000원 ÷ 30%' in answer(state)
    assert '국비 필요액 500,000,000.00원' in answer(state)
    assert '자부담 필요액 200,000,000.00원' in answer(state)
    assert state.get('clarification') is None
    assert 'region' not in state['fields']


def test_administration_cost_is_confirmed_once_then_subtracted_from_the_designated_payer():
    opened = ask(QUESTION)
    pending = ask('시비 한도에는 정산 인력 비용도 들어갑니다.', opened)
    assert '같은 비율로 분담하나요' in answer(pending)
    assert pending['funding_ceiling']['shares'] == opened['funding_ceiling']['shares']
    assert pending['funding_ceiling']['budgets'] == opened['funding_ceiling']['budgets']
    with_cost = ask('정산 인력비는 시비에서만 3천만원을 따로 지급합니다.', pending)
    assert '분담 대상 총사업비 상한은 900,000,000원' in answer(with_cost)
    assert '시비 · 사용 가능한 금액 270,000,000원 ÷ 30%' in answer(with_cost)
    assert '별도 정산비 30,000,000원' in answer(with_cost)
    assert with_cost.get('clarification') is None
    amount_only = ask('3천만원입니다.', pending)
    assert '정산 비용 30,000,000원을 기록했습니다' in answer(amount_only)
    assert '금액을 알려주세요' not in answer(amount_only)
    assert '900,000,000원' in answer(ask('별도예요.', amount_only))
    included = ask('정산 비용도 총사업비에 넣어 같은 비율로 분담합니다.', pending)
    assert '분담 대상 총사업비 상한은 1,000,000,000원' in answer(included)


def test_binding_revenue_changes_and_unassigned_percentage_requires_a_confirmation():
    config = None
    opened = ask(QUESTION, config=config)
    second = ask('국비 한도는 4억원입니다.', opened, config=config)
    assert '국비 · 사용 가능한 금액 400,000,000원 ÷ 50%' in answer(second)
    assert '800,000,000원' in answer(second)
    invalid = ask('국비 40%로 바꿔 주세요.', second)
    assert '합계 100%' in answer(invalid)
    assert '800,000,000원' not in answer(invalid)
    confirmed = ask('시비 40%로 바꾸겠습니다.', invalid)
    assert '750,000,000원' in answer(confirmed)


def test_project_cost_is_not_computed_from_shares_of_public_support_alone():
    separate = ask('공공지원금을 국비 60%, 시비 40%로 분담합니다. 시비 한도 2억원이면 총사업비 상한은 얼마인지 알려주세요.')
    assert '공공지원금이 차지하는 비율도' in answer(separate)
    assert '500,000,000원' not in answer(separate)
    corrected = ask('총사업비 기준입니다.', separate)
    assert '500,000,000원' in answer(corrected)


def test_another_policy_question_does_not_modify_the_prior_ceiling():
    opened = ask(QUESTION)
    other = ask('새 질문입니다. 서울 강남구의 보일러 지원을 시비 5천만원으로 검토해 주세요.', opened)
    assert '분담 대상 총사업비 상한' not in answer(other)
    assert other.get('funding_ceiling', {}).get('revision') != other['revision']


def test_groq_verifies_literal_roles_and_does_not_supply_the_arithmetic(monkeypatch):
    config = provider.connection('https://api.groq.com/openai/v1', 'test-model', 'test-key')
    requests = []

    def grounded(_instructions, payload, _schema, **_options):
        requests.append(payload)
        for row in payload['source_inputs']:
            assert row['quote'] in payload['question']
        return {'input_ids': [row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider, 'request_json', grounded)
    state = ask(QUESTION, config=config)
    assert '1,000,000,000원' in answer(state)
    assert [item['key'] for item in requests[0]['source_inputs']] == [
        'share:national', 'share:city', 'share:private', 'cap:city']
    assert state['extraction']['interpreter'] == 'compatible_llm'
    assert state['extraction']['applied_fields']['cap:city'] == 300_000_000

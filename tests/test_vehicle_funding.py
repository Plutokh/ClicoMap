from copy import deepcopy

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.grounded_reply import turn_extraction
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.calculation_record import build as record_columns
from clicomap.reporting.conversation import exports


REGIONS = [dict(code='41461', name='경기도 용인시 처인구'), dict(code='41463', name='경기도 용인시 기흥구')]
OPEN = '용인시에서 경유 화물차 100대 조기폐차와 신형 전기차 35대 지원을 같은 5년 기준으로 비교해 주세요.'
RATES = '조기폐차 차량 한 대당 공공지원금 300만원, 전기차 대당 보조금 800만원으로 비교해 주세요.'
CHARGE = '충전기 공사비는 총 1억 2천만원입니다.'


def ask(text, state=None, **options):
    return respond(state, text, {'regions': REGIONS}, today='2026-12-02', **options)


def costs(state):
    return {row['label']: row['value'] for row in state['result']['metrics']}


def test_vehicle_cost_inputs_remain_bound_during_region_and_period_followups(monkeypatch):
    from clicomap.assistant import provider

    def confirm(_instructions, payload, _schema, **options):
        assert all(row['quote'] in payload['question'] for row in payload['source_inputs'])
        return {'input_ids': [row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider, 'request_json', confirm)
    state = None
    for text in (OPEN, '충전기 공사비도 시비에 넣어 주세요.', '용인시 처인구로 봐주세요.', CHARGE, RATES):
        state = ask(text, state, use_llm=True, config=object())
        extraction = turn_extraction(state)
        assert extraction['interpreter'] == 'compatible_llm'
        assert extraction['ai_updates'] == extraction['applied_fields']
    assert state['fields']['place']['code'] == '41461'
    assert state['clarification'] is None
    assert costs(state) == {'조기폐차 차량 지원금': 300_000_000, '전기차 차량 지원금': 280_000_000,
                            '충전기 공사비 시비': 120_000_000, '전기차안 일회성 공공 지출': 400_000_000,
                            '일회성 지출 차이 · 전기차안 − 조기폐차안': 100_000_000}
    revised = ask('기간은 3년으로 바꿔 주세요.', state)
    assert revised['fields'] == {**state['fields'], 'years': 3} and costs(revised) == costs(state)
    assert '배출 감축을 비교하려면' in revised['messages'][-1]['content']
    assert validate_result(state['result']) == state['result']
    assert '400,000,000' in exports(revised['result'])['html']
    changed = deepcopy(state['result'])
    changed['document']['work'][-1]['value'] = 1
    with pytest.raises(ValueError):
        validate_result(changed)


def test_total_installation_price_is_not_the_public_share_without_an_explicit_scope():
    state = ask(CHARGE, ask(RATES, ask(OPEN)))
    assert state['fields']['charger_cost'] == 120_000_000
    assert '전기차안 일회성 공공 지출' not in costs(state)
    assert state['pending_recheck']['keys'] == ['charger_scope']
    partial = ask('충전기 공사비 중 시비 부담액은 4천만원이에요.', state)
    assert costs(partial)['충전기 공사비 시비'] == 40_000_000
    assert costs(partial)['일회성 지출 차이 · 전기차안 − 조기폐차안'] == 20_000_000
    invalid = ask('시비 부담액은 2억원이에요.', partial)
    assert invalid['result'] == partial['result'] and '총액 이하' in invalid['clarification']['prompt']
    excluded = ask('충전기 공사비는 이번 비교에서 제외해 주세요.', partial)
    assert '충전기 공사비 시비' not in costs(excluded)
    assert costs(excluded)['전기차안 일회성 공공 지출'] == 280_000_000
    ambiguous = ask('충전기 공사비는 전액 시비가 아니에요. 국비와 분담해야 합니다.', partial)
    assert ambiguous['fields']['charger_scope'] == 'unresolved'
    assert '전기차안 일회성 공공 지출' not in costs(ambiguous)


def test_vehicle_funding_replays_edited_checklist_and_renders_record():
    initial = ask('충전기 공사비도 시비에 넣어 주세요.', ask(OPEN))
    assert initial['pending_recheck']['keys'] == ['charger_cost']
    state = ask('1억 2천만원', initial)
    assert costs(state)['충전기 공사비 시비'] == 120_000_000
    question = to_question(checklist(state, REGIONS), {'scrap_rate': 3_000_000, 'ev_rate': 8_000_000})
    ready = ask(question, state)
    _, formulas, outputs = record_columns(ready['result'])
    assert formulas[-1].expression == '400,000,000 − 300,000,000 = 100,000,000원'
    assert outputs[-1].expression == '100,000,000원'

    app = AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.model_implementation import render\n'
                              'render(st.session_state["active"], st.session_state["regions"])')
    app.session_state['active'] = ready
    app.session_state['regions'] = REGIONS
    app.run()
    assert not app.exception
    html = next(item.proto.body for item in app.get('html') if 'cw-calculation-record' in item.proto.body)
    for label in ('실제 적용값', '숫자를 대입한 식', '분석 화면 결과', '400,000,000', '100,000,000'):
        assert label in html
    analysis = AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.conversation_workspace import _result\n'
                                   '_result(st.session_state["result"])')
    analysis.session_state['result'] = ready['result']
    analysis.run()
    assert not analysis.exception
    assert any('400,000,000' in metric.value for metric in analysis.metric)


def test_single_policy_does_not_become_a_funding_comparison():
    state = ask('용인시 처인구에서 노후 경유 화물차 50대를 조기폐차하고 싶어요.')
    assert state['route'] != 'vehicle_funding' and not state['result']


def test_annual_vehicle_quantity_needs_a_total_for_the_evaluation_period():
    state = ask(OPEN.replace('신형 전기차', '매년 신형 전기차'))
    assert state['route'] == 'vehicle_funding' and 'ev_count' not in state['fields']
    assert not state['result']


def test_charger_unit_price_is_not_applied_as_total_construction_cost():
    initial = ask('충전기 공사비도 시비에 넣어 주세요.', ask(OPEN))
    state = ask('충전기 공사비는 3천만원씩 들어요.', initial)
    assert state['fields'] == initial['fields'] and state['result'] is None
    assert '공사비 합계' in state['clarification']['prompt']

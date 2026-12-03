import pytest

from pathway_support import request
from clicomap.assistant.conversation import new_state, respond
from clicomap.assistant.conversation_state import calculation_source
from clicomap.assistant.pathway_conversation import calculate
from clicomap.assistant.pathway_edits import edit_request
from clicomap.assistant.pathway_target_removal import current
from clicomap.assistant.pathway_year_targets import RULES, resize_change
from clicomap.reporting.calculation_record import build


def _edit(plan, wording):
    return edit_request(plan, wording)[0]


def _turn(state, wording, **kwargs):
    return respond(state, wording, {}, today='2026-12-03', **kwargs)


def _two_goals():
    return _edit(request(), '2028년 12월까지 PM2.5 누적 최소 10kg; 첫해 PM2.5 최소 1kg')


@pytest.mark.parametrize('wording,kind', [
    ('PM2.5 누적 감축 목표만 빼줘.', 'cumulative'),
    ('2028년 말 PM2.5 최소 10kg 목표는 삭제해줘.', 'cumulative'),
    ('첫해 PM2.5 감축 목표를 해제해줘.', 'yearly'),
    ('1년차 미세먼지 하한을 제거해줘.', 'yearly'),
])
def test_remove_only_the_selected_floor_in_an_active_calculation(wording, kind):
    plan = _two_goals()
    state = _turn(calculate(new_state(), plan), wording)
    result = state['result']
    updated = result['document']['request']
    assert updated['targets']==[row for row in plan['targets'] if row['kind']!=kind]
    assert updated['mode']==plan['mode'] and updated['goal']==plan['goal']
    assert updated['policies']==plan['policies'] and updated['budget_krw']==plan['budget_krw']
    inputs,equations,outputs = build(result)
    assert inputs[0].label=='해제한 감축 목표' and equations[0].expression.endswith('하한 제약 해제')
    assert '계산에 남은 감축 목표 1건' in outputs[0].expression
    assert '충족' in outputs[1].expression


@pytest.mark.parametrize('reply', ['첫해', '2번', '1년차 PM2.5 최소 1kg'])
def test_short_reply_confirms_the_scope_with_both_authored_turns(reply, monkeypatch):
    plan = _two_goals()
    original = 'PM2.5 감축 목표는 제외해줘.'
    state = _turn(calculate(new_state(), plan), original)
    assert not state['result'] and len(state['clarification']['choices'])==3
    assert _turn(state, '날씨 좋은데')['fields']==state['fields']
    def select(_system, payload, _schema, **_kwargs):
        return {'input_ids': [row['id'] for row in payload['source_inputs']]}
    monkeypatch.setattr('clicomap.assistant.provider.request_json', select)
    answer = _turn(state, reply, use_llm=True, config={'model':'test'})
    assert answer['result']['document']['request']['targets']==[plan['targets'][0]]
    proof = calculation_source(answer)['confirmed_inputs']
    assert [(row['quote'],row['scope_quote'],row['value']) for row in proof if row['key'].endswith('_removed')]==[(original,reply,True)]


def test_rejected_provider_never_changes_the_plan(monkeypatch):
    plan = _two_goals()
    def select(*_args, **_kwargs):
        return {'input_ids': ['made_up']}
    monkeypatch.setattr('clicomap.assistant.provider.request_json', select)
    state = _turn(calculate(new_state(),plan), '누적 PM2.5 감축 목표를 빼주세요.', use_llm=True, config={'model':'test'})
    assert state['fields']['pathway_request']==plan
    assert state['extraction']['interpreter']=='llm_rejected'


def test_last_floor_is_held_until_an_explicit_comparison_change():
    plan = _edit(request(), '2028년 12월까지 PM2.5 누적 최소 10kg을 명목 최소비용으로 달성해줘')
    active = calculate(new_state(), plan)
    state = _turn(active, 'PM2.5 목표 빼줘')
    assert state['fields']['pathway_request']==plan and '하나 이상' in state['clarification']['prompt']
    canceled = _turn(state, '변경 취소')
    assert canceled['result']==active['result']
    updated=_turn(state, '예산 내 NOx 감축 최대화')['result']['document']['request']
    assert not updated['targets'] and updated['mode']=='max_reduction' and updated['goal']=='NOx'
    assert _edit(plan,'PM2.5 목표를 빼고 예산 내 NOx 감축 최대화')['targets']==[]


def test_repeating_floor_and_its_explicit_exceptions_are_independent():
    plan = _edit(request(36), '매년 NOx 최소 10kg; 둘째 해 NOx 최소 30kg')
    first = _edit(plan, '첫해 NOx 목표만 해제해줘')
    changed = _edit(first, '매년 NOx 최소 15kg')
    assert [(row['month'],row['minimum_kg']) for row in changed['targets']]==[(23,30.),(35,15.)]
    assert changed['provenance'][RULES]['NOx']['excluded_months']==[11]
    longer = resize_change(changed,48)
    assert [(row['month'],row['minimum_kg']) for row in longer['added']]==[(47,15.)]
    no_rule = _edit(changed, '매년 적용되는 NOx 반복 목표는 없애줘')
    assert [(row['month'],row['minimum_kg']) for row in no_rule['targets']]==[(23,30.)]
    assert not resize_change(no_rule,48)['added']
    reinstated=_edit(first,'첫해 NOx 최소 10kg')
    assert not current(reinstated) and reinstated['provenance'][RULES]['NOx']['excluded_months']==[]


@pytest.mark.parametrize('wording', [
    '첫해 PM2.5 감축 목표를 삭제하지 마.', 'PM2.5 목표 해제 방법이 뭐야?',
    '화면에서 PM2.5 누적 목표를 빼줘.', 'CO2 하한을 해제해줘.', '2026년 12월 PM2.5 목표는 해제해줘.',
    'NOx 또는 PM2.5 목표는 삭제해줘.',
])
def test_non_edits_and_mismatches_do_not_apply_a_removal(wording):
    with pytest.raises(ValueError):
        _edit(_two_goals(), wording)

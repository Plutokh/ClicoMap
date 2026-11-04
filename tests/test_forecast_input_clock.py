import pytest

from clicomap.planning.forecast_review_focus import DEFAULT,FocusIssue,interpret


@pytest.mark.parametrize('question',[
    '전날 관측자료가 없고 하루 늦게 들어오면 포함률은?',
    '이틀 전 관측까지만 사용하면 포함률은?',
    '관측자료가24시간 지연되면 PM2.5 예측 오차는?',
    '전일 관측자료를 제외하면 예측 오차는?',
    '관측자료가 이틀 늦게 들어올 때도 같은 정확도야?',
])
def test_unconnected_input_clock_never_silently_uses_one_step_scores(question):
    with pytest.raises(FocusIssue) as caught:interpret(question)
    assert caught.value.keys==['input_clock']
    assert '대신 답하지 않습니다' in str(caught.value)


def test_release_is_explicit_and_does_not_reset_scoring_focus():
    high,_=interpret('관측농도35이상인 날 Timestral PM 단독의 과소예측은?')
    value,stated=interpret('관측자료 지연 조건을 해제하고 기존 관측 입력 기준으로 비교해줘',high)
    assert value==high and 'input_clock' in stated
    for question in ('2026년1월부터4월까지는?','그래프로 보여줘','Timestral PM 단독으로 볼게','검토 기준 초기화'):
        assert 'input_clock' not in interpret(question,high)[1]


@pytest.mark.parametrize('question',[
    '관측자료 지연 조건을 해제하지 말아줘',
    '관측자료 지연 조건을 해제하면 되는 건가?',
    '관측자료 지연 조건을 해제하고 이틀 전 관측까지만 사용해줘',
])
def test_negated_or_questioned_release_never_discards_input_constraint(question):
    with pytest.raises(FocusIssue) as caught:interpret(question)
    assert caught.value.keys==['input_clock']


def test_ordinary_onset_observation_conditions_are_not_input_delays():
    value,_=interpret('전일 관측과 비교해 관측농도35초과로 급상승한 날')
    assert value['subset']=='onset' and value['operator']=='gt'


def test_input_clock_confirmation_keeps_unopposed_method_and_date_changes():
    from clicomap.assistant.conversation import respond
    from scripts.research.audit_question_flows import resources
    data=resources()
    state=respond(None,'서울 강남구2025년 관측자료가24시간 지연되면 PM2.5 예측 오차는?',data,today='2026-11-05')
    state=respond(state,'Timestral PM 단독으로 볼게',data,today='2026-11-05')
    assert not state['result'] and state['forecast_context']['review_focus']['reference']=='timestral_pm'
    state=respond(state,'2026년1월부터4월까지는?',data,today='2026-11-05')
    assert not state['result']
    state=respond(state,'관측자료 지연 조건을 해제하고 기존 관측 입력 기준으로 비교해줘',data,today='2026-11-05')
    assert state['result']['document']['focus']['reference']=='timestral_pm'
    assert state['result']['document']['start']=='2026-01-01'


def test_effect_only_scope_does_not_remove_other_policy_candidates():
    from clicomap.assistant.pathway_conversation import public_focus
    assert public_focus({'public_focus':'both'},'버스만 효과 지연6개월이라는 뜻이야')=='both'
    assert public_focus({'public_focus':'both'},'보일러만 효과 시간상수3개월')=='both'
    assert public_focus({'public_focus':'both'},'버스만 지원해줘')=='bus'
    assert public_focus({'public_focus':'both'},'버스는 제외하고 보일러만 해줘')=='boiler'

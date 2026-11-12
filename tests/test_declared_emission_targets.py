"""Check that a mass target's role, scope and calculation stay explicit."""
import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.feasibility_intake import declared_mass
from portfolio_support import resources


ASK = '서울 마포구입니다. 정책 담당 부서가 먼지 10을 줄이라고 전달했습니다. 단위와 물질이 불명확하면 어떤 확인 질문이 필요한가요?'
GOAL = '목표는 직접 배출 PM2.5 10kg입니다.'


def run(text,state=None,*,ai=False):
    catalogue = resources()
    if not any(row['code']=='11440' for row in catalogue['regions']):
        catalogue['regions'] = [*catalogue['regions'],dict(code='11440',name='서울특별시 마포구')]
    return respond(state,text,catalogue,use_llm=ai,config=object(),today='2026-11-12')


def test_corpus_flow_asks_for_units_then_mass_role_before_calling_ai(monkeypatch):
    first = run(ASK)
    assert 'kg·톤이면 배출 질량' in first['messages'][-1]['content']
    assert first['fields']['region']=='11440'
    monkeypatch.setattr(provider,'request_json',lambda *a,**k:pytest.fail('ambiguous role must be clarified before calling AI'))
    ambiguous = run(GOAL,first,ai=True)
    assert not ambiguous['result']
    assert ambiguous['fields']['region']=='11440'
    assert 'pm25_minimum_tonnes' not in ambiguous['fields']
    assert ambiguous['clarification']['choices']==['PM2.5 10kg 감축 목표로 검토','PM2.5 10kg 배출량 상한으로 검토']
    assert ambiguous['pending_recheck']['context']['amount']==10


def test_confirmed_reduction_records_corrected_amount_without_choosing_a_policy():
    state = run(GOAL,run(ASK))
    state = run('2년 동안 검토할 거예요.',state)
    assert state['fields']['years']==2 and state['pending_recheck']
    state = run('PM2.5 12kg 감축 목표로 검토',state)
    assert state['fields']['pm25_minimum_tonnes']==.012
    assert state['fields']['region']=='11440' and state['fields']['years']==2
    assert state['route'] is None and not state['result']
    assert '12kg 감축 목표' in state['messages'][-1]['content']
    assert 'feasibility_recheck' not in state['fields'] and 'pending_recheck' not in state


def test_absolute_cap_uses_baseline_and_checks_post_policy_user_values():
    state = run(GOAL,run(ASK))
    state = run('배출량 상한으로 검토하고 기준 배출량은 0.025톤으로 가정해요.',state)
    assert '기준 25kg − 상한 10kg = 15kg' in state['messages'][-1]['content']
    assert state['pending_recheck']['context']['confirmed_cap']
    assert 'pm25_minimum_tonnes' not in state['fields']
    state = run('시행 후 예상 배출량은 8kg입니다.',state)
    assert '8kg은 상한 충족' in state['messages'][-1]['content']
    state = run('시행 후 예상 배출량은 12kg입니다.',state)
    assert '상한 2kg 초과' in state['messages'][-1]['content']
    state = run('평가 기간을 2년으로 바꿔줘',state)
    assert state['fields']['years']==2
    assert 'baseline_tonnes' not in state['pending_recheck']['context']
    assert '같은 배출원과 기간' in state['messages'][-1]['content']


def test_confirmed_cap_owns_the_reply_when_user_echoes_the_shared_source_scope():
    state = run(GOAL)
    state = run('PM2.5 10kg 배출량 상한으로 검토',state)
    state = run('같은 배출원과 기간의 기준 배출량은 25kg입니다.',state)
    assert '기준 25kg − 상한 10kg = 15kg' in state['messages'][-1]['content']
    assert state['pending_recheck']['context']['baseline_tonnes']==.025


def test_existing_baseline_below_cap_leaves_headroom():
    state = run('PM2.5 배출량 상한은 10kg입니다.')
    assert '같은 배출원과 기간' in state['clarification']['prompt']
    state = run('기준 배출량 8kg입니다.',state)
    assert '여유는 2kg' in state['messages'][-1]['content']
    assert 'pm25_minimum_tonnes' not in state['fields']


def test_cap_keeps_waiting_for_a_point_baseline_for_the_same_scope():
    state = run('PM2.5 배출량 상한은 10kg입니다.')
    state = run('기준 배출량 25kg입니다.',state)
    for text in ('기준 배출량 8kg 이하입니다.','다른 공장의 기준 배출량 8kg입니다.'):
        checked = run(text,state)
        assert 'baseline_tonnes' not in checked['pending_recheck']['context']
        assert '같은 배출원과 기간' in checked['clarification']['prompt']


def test_another_pollutant_or_new_task_does_not_reuse_ambiguous_mass():
    state = run(GOAL)
    other = run('NOx 30kg 감축 목표로 검토',state)
    assert other['pending_recheck']['context']['species']=='PM2.5'
    assert 'pm25_minimum_tonnes' not in other['fields']
    new = run('새 질문. 서울 강남구에서 3년간 NOx 최소100kg을 가장 적은 공공지원금으로 달성해줘',state)
    assert new['route']=='portfolio'
    assert new['fields']['nox_minimum_tonnes']==.1
    assert 'pm25_minimum_tonnes' not in new['fields']


def test_explicit_and_ratio_targets_are_not_misclassified():
    assert declared_mass('감축 목표는 직접 배출 PM2.5 0.012톤입니다.')=={'field':'pm25_minimum_tonnes','tonnes':.012}
    assert declared_mass('목표는 PM2.5 10kg/일입니다.') is None
    assert declared_mass('목표는 PM2.5 10kg 말고 새로운 수치를 확인할게요.') is None


@pytest.mark.parametrize('text',[
    '충남 당진시에서 발전소와 제철소 배출을 같이 줄이면 초미세먼지 농도 효과를 더해도 되나요?',
    '석탄 발전에서 SOx를 줄이고 제철소에서 NOx를 줄이려 합니다. 두 조치를 동시에 하면 각각 추정한 농도 개선을 더해도 되나요?',
])
def test_joint_concentration_question_explains_the_four_matched_scenarios(text,monkeypatch):
    monkeypatch.setattr(provider,'request_json',lambda *a,**k:pytest.fail('the method explanation needs no AI'))
    state = run(text,ai=True)
    assert state['explanation']['card']=='joint_concentration' and not state['result']
    answer=state['messages'][-1]['content']
    assert 'A만 시행, B만 시행, A·B 동시 시행' in answer
    assert '모형 불확실성' in answer and 'epa.gov' in answer

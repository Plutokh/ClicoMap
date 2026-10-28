"""Safety regressions discovered by the model-unaware novice question audit."""
import json
import pytest

from clicomap.assistant.conversation import new_state,respond,exports
from clicomap.assistant.conversation_parse import local,validate
from clicomap.assistant.policy_constraints import nara_reference_allowed
from municipal_support import resources


def ask(s,text,r,**kwargs):return respond(s,text,r,today='2026-10-29',**kwargs)


def excluded_case(r,**kwargs):
    s=ask(new_state(),'시민 불편이 큰 차량 규제는 빼고 가능한 대안을 비교해주세요.',r,**kwargs)
    s=ask(s,'서울 강남구에서 3일 동안 검토합니다.',r)
    return ask(s,'설명용 목표·비용 가정 사용',r)


def test_excluded_vehicle_is_not_calculated_or_recommended_after_clarification():
    r=resources();s=excluded_case(r);result=s['result'];assert result
    plans=[p for p in result['document']['candidates'] if p['id']!='baseline']
    assert plans and all(p['policy']=='industrial_operation' for p in plans)
    assert s['fields']['excluded_policies']=='vehicle_restriction'
    assert any(x['label']=='비교에서 제외한 정책' for x in result['inputs'])
    assert json.loads(exports(result)['json'])==result
    pair=ask(new_state(),'서울 강남구에서3일 동안 차량 운행제한과 사업장 가동조정을 비교해줘',r)
    pair=ask(pair,'설명용 목표·비용 가정 사용',r)
    industry=next(p for p in pair['result']['document']['candidates'] if p['id']=='industrial_operation')
    assert plans[0]['reductions']==industry['reductions']
    assert plans[0]['gross_cost_million']==industry['gross_cost_million']


def test_explicit_reinclusion_restores_roster_instead_of_silently_selecting_only_vehicle():
    r=resources();s=excluded_case(r)
    s=ask(s,'차량 규제도 다시 포함해서 비교해줘',r)
    assert s['result']
    assert {p['policy'] for p in s['result']['document']['candidates'] if p['id']!='baseline'}=={'vehicle_restriction','industrial_operation'}
    assert not s['fields'].get('excluded_policies') and 'included_policies' not in s['fields']


def test_ai_policy_proposal_cannot_restore_an_explicitly_excluded_policy(monkeypatch):
    from clicomap.assistant import provider
    monkeypatch.setattr(provider,'request_json',lambda *a,**k:dict(route='comparison',updates=[dict(key='policy',value='vehicle_restriction',quote='차량 규제는 빼고')]))
    r=resources();s=ask(new_state(),'서울 강남구에서3일 동안 차량 규제는 빼고 다른 대안을 비교해줘',r,use_llm=True,config=object())
    assert s['fields'].get('policy')!='vehicle_restriction'
    assert 'policy' not in s['extraction']['ai_updates']
    assert next(p for p in s['extraction']['proposals'] if p['key']=='policy')['status']=='ignored'
    s=ask(s,'설명용 목표·비용 가정 사용',r)
    assert all(p['policy']!='vehicle_restriction' for p in s['result']['document']['candidates'])


def test_excluding_all_available_candidates_does_not_resurrect_one():
    r=resources();s=ask(new_state(),'서울 강남구에서3일 동안 차량 규제는 빼고 사업장 가동조정도 제외해줘',r)
    assert not s['result'] and '모두 제외' in s['clarification']['prompt']


@pytest.mark.parametrize('phrase',['차량 규제는 제외하지 말고 비교','차량 운행제한도 다시 포함','차량 규제는 빼지 말아줘'])
def test_double_negative_is_not_an_exclusion(phrase):
    _,fields,_=local(phrase,resources()['regions'])
    assert not fields.get('excluded_policies') and fields['included_policies']=='vehicle_restriction'
    validate(fields,resources()['regions'])


@pytest.mark.parametrize('question',[
    '나라호 2023년 기록은 말고 부산항 전체의 육상전력 도입 효과를 알려주세요.',
    '나라호의 2023년 공개 기록이 아니라 인천항 투자 효과를 알려줘',
    '부산항 전체를 나라호 2023년 자료로 비교해줘',
    '나라호 2023년 사용량은 제외해줘',
])
def test_an_unrelated_or_rejected_reference_does_not_become_the_numeric_answer(question):
    from clicomap.data_access.shore_power import load_shore_power
    r=resources();r['shore']=load_shore_power()
    s=ask(new_state(),question,r)
    assert not s['result'] and not s['clarification']['choices']
    assert '대체해 계산하지 않습니다' in s['clarification']['prompt']


def test_explicit_reference_lookup_and_site_changes_keep_the_correct_boundary():
    from clicomap.data_access.shore_power import load_shore_power
    r=resources();r['shore']=load_shore_power()
    s=ask(new_state(),'나라호 2023년 공개 기록 보기',r);assert s['result']['kind']=='shore'
    original=s['result'];s=ask(s,'부산항 전체의 육상전력 투자 효과로 바꿔줘',r)
    assert not s['result'] and s['history'][0]['result']==original
    s=ask(s,'부산항 사업이 아니라 나라호 2022년 공개 기록만 볼게요',r)
    assert s['result']['document']['request']['year']==2022
    assert json.loads(exports(s['result'])['json'])==s['result']


def test_reference_parameter_only_followup_retains_site():
    assert nara_reference_allowed('나라호 2023년 요금\n추가 조건: 2022년으로 바꿔줘')
    assert not nara_reference_allowed('나라호 2023년 요금\n추가 조건: 인천항 전체 사업으로 바꿔줘')

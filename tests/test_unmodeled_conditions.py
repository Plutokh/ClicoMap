"""Followup holdouts: unknown constraints survive proxy consent and AI proposals."""
import json
import pytest
from clicomap.assistant.conversation import new_state,respond,exports
from clicomap.assistant.portfolio_parse import CONFIRM
from clicomap.assistant.conversation_models import validate_result
from clicomap.planning.documents import fingerprint
from portfolio_support import resources

BASE='서울 강남구에서1년간 예산1억원으로 NOx 최소100kg을 줄이는 정책 조합을 찾아줘. '


def ask(s,q,r):return respond(s,q,r,today='2026-10-29')


@pytest.mark.parametrize('constraint,key,withdraw',[
 ('O₃는 증가하지 않도록 해줘.','ozone','오존 조건은 이번 계산에서 제외'),
 ('CO2도 최소1톤 감축해야 해.','carbon','탄소'),
 ('SO2는 늘지 않게 해줘.','so2','SO2 조건은 이번 계산에서 제외'),
 ('전담 인력은2명뿐이고 추가 인력 채용은 불가능해.','staffing','인력 제약은 이번 계산에서 제외'),
 ('올해 조례를 개정해야 하는 정책은 제외해.','legislation','조례 제약은 이번 계산에서 제외'),
 ('소음이 늘어나는 방식은 제외해.','noise','소음 제약은 이번 계산에서 제외'),
 ('구청 소유 시설에서만 시행할 수 있어.','ownership','소유 제약은 이번 계산에서 제외'),
 ('민간에서 부담하는 금액도0원이어야 해.','private_cost','민간 부담 제약은 이번 계산에서 제외'),
 ('시설 설치 공간은 전혀 없어.','space','설치 공간 제약은 이번 계산에서 제외'),
 ('올해는 차량 지원사업 자체를 할 수 없어.','vehicle_support','차량 지원 제약은 이번 계산에서 제외'),
])
def test_binding_conditions_are_not_waived_by_generic_proxy_consent(constraint,key,withdraw):
    r=resources();s=ask(new_state(),BASE+constraint,r)
    assert s['fields']['nox_minimum_tonnes']==.1
    assert not s['result'] and key in s['fields']['unmodeled_conditions'].split('|')
    s=ask(s,CONFIRM,r);assert not s['result']
    s=ask(s,'예산2억원으로 바꿔줘',r)
    assert not s['result'] and s['fields']['budget_million']==200
    if key=='carbon':withdraw='CO2 조건은 이번 계산에서 제외'
    s=ask(s,withdraw,r);assert s['result'],s['clarification']
    assert not s['fields'].get('unmodeled_conditions') and key in s['fields']['waived_conditions'].split('|')
    result=s['result'];assert json.loads(exports(result)['json'])==result
    assert any(i['label']=='사용자가 이번 계산 범위에서 제외한 제약' for i in result['inputs'])
    assert '해당 조건까지 만족' in result['limitations'][-1]
    s=ask(s,constraint,r);assert not s['result'] and key not in s['fields'].get('waived_conditions','').split('|')


def test_multiple_pending_constraints_are_removed_individually():
    r=resources();s=ask(new_state(),BASE+'O3는 증가하지 않아야 하고 소음이 늘어나는 방식은 제외해.',r)
    assert set(s['fields']['unmodeled_conditions'].split('|'))=={'ozone','noise'}
    s=ask(s,'오존 조건은 이번 계산에서 제외',r)
    assert not s['result'] and s['fields']['unmodeled_conditions']=='noise'
    s=ask(s,'소음 제약은 이번 계산에서 제외',r)
    if not s['result']:s=ask(s,CONFIRM,r)
    assert s['result'] and set(s['fields']['waived_conditions'].split('|'))=={'ozone','noise'}


def test_unclear_followup_and_policy_change_keep_pending_requirements_until_explicit_new_question():
    r=resources();s=ask(new_state(),BASE+'소음이 늘어나는 방식은 제외해.',r)
    s=ask(s,'그 조건은 꼭 지켜줘',r)
    assert not s['result'] and s['fields']['unmodeled_conditions']=='noise' and s['fields']['budget_million']==100
    s=ask(s,'다른 정책을 알아볼래요',r)
    assert not s['result'] and s['fields']['unmodeled_conditions']=='noise'
    s=ask(s,'새 질문입니다. '+BASE,r)
    assert not s['fields'].get('unmodeled_conditions')


def test_ai_cannot_remove_unmodeled_conditions(monkeypatch):
    from clicomap.assistant import provider
    monkeypatch.setattr(provider,'request_json',lambda *a,**k:dict(route='portfolio',updates=[dict(key='released_conditions',value='ozone',quote='O3는 증가하지 않아야 해')]))
    r=resources();s=respond(new_state(),BASE+'O3는 증가하지 않아야 해',r,today='2026-10-29',use_llm=True,config=object())
    assert not s['result'] and s['fields']['unmodeled_conditions']=='ozone'
    assert s['extraction']['proposals'][0]['status']=='ignored'


@pytest.mark.parametrize('q',['오존 조건은 이번 계산에서 제외하지 말아줘','오존 조건은 이번 계산에서 빼지 말아줘','O3 조건은 제외하지 말고 유지해줘',
 '오존 조건은 이번 계산에서 제외하면 안 돼','O3 조건은 이번 계산에서 빼면 안 돼','O3 조건은 이번 계산에서 제외해선 안 돼'])
def test_do_not_remove_is_never_an_acknowledgement_to_waive(q):
    r=resources();s=ask(new_state(),BASE+'O3는 증가하지 않아야 해',r)
    s=ask(s,q,r)
    assert not s['result'] and s['fields']['unmodeled_conditions']=='ozone'


def test_result_validation_rejects_a_numeric_record_with_an_unapplied_requirement():
    r=resources();s=ask(new_state(),BASE,r);s=ask(s,CONFIRM,r);result=s['result'];assert result
    result['adapter_request']['fields']['unmodeled_conditions']='ozone'
    result['seal']=fingerprint({k:v for k,v in result.items() if k!='seal'})
    with pytest.raises(ValueError,match='미연결 제약'):validate_result(result)


def test_health_withdrawal_and_indoor_exposure_do_not_get_a_false_health_gate():
    r=resources();s=ask(new_state(),'건강 편익은 빼고 '+BASE,r)
    assert s['fields'].get('decision_context')!='health'
    s=ask(new_state(),'실내 공기청정기를 더 놓으면 PM2.5 노출 농도를 얼마나 줄일 수 있을까?',r)
    assert s['route']=='indoor' and s['fields'].get('decision_context')!='health'


@pytest.mark.parametrize('q',[
 '우리 항만 전체의 육상전력 도입 효과를 나라호2023년 기록을 참고해서 계산해줘.',
 '나라호는2023년 예시로만 참고하고 부산 신항 전체의 육상전력 투자비를 계산해줘.',
])
def test_generic_or_new_port_names_do_not_reopen_an_unrelated_reference(q):
    from clicomap.data_access.shore_power import load_shore_power
    r=resources();r['shore']=load_shore_power();s=ask(new_state(),q,r)
    assert not s['result']
    s=ask(s,'나라호2023년 자료는 참고만 할게요',r);assert not s['result']
    s=ask(s,'나라호2023년 공개 기록만 볼게요',r);assert s['result']['kind']=='shore'


@pytest.mark.parametrize('fuel',['화목','펠릿','연탄','기름'])
def test_other_baseline_fuels_cannot_be_replaced_by_an_lng_to_lng_coefficient(fuel):
    r=resources();s=ask(new_state(),'서울 강남구에서1년간 예산1억원으로 '+fuel+' 보일러 교체 정책을 추천해줘. NOx 감축량 최대.',r)
    assert not s['result'] and '자동으로 바꾸어 계산하지 않습니다' in s['clarification']['prompt']

from copy import deepcopy
import json
import pytest
from clicomap.assistant.conversation import new_state,respond,exports
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.portfolio_parse import CONFIRM as GENERAL
from clicomap.assistant.inventory_proxy_intake import CONFIRM,CONFIRMED
from clicomap.assistant import provider
from clicomap.assistant.interpretation import create as trace
from clicomap.reporting.municipal_brief import create,exports as report_exports,validate as validate_review
from inventory_proxy_support import resources
from municipal_support import context

QUESTION='서울 강남구에서2026-11-01부터3년간 NOx를 최소200kg 줄이면서 SOx가 늘지 않는 최소 공공지원금을 알려줘. 설치 준비는0일이야.'


def ask(s,q,r):return respond(s,q,r,today='2026-10-29')


def test_general_consent_does_not_enable_common_fuel_proxy_and_result_replays_everywhere():
    r=resources();s=ask(new_state(),QUESTION,r)
    assert not s['result'] and CONFIRM in s['clarification']['choices']
    s=ask(s,GENERAL,r);assert not s['result'] and CONFIRM in s['clarification']['choices']
    s=ask(s,CONFIRM,r);assert s['result'],s['clarification']
    d=s['result']['document'];assert d['model']=='inventory_calendar_policy_v1'
    p=next(p for p in d['candidates'] if p['id']==d['display_plan_id']);assert p['quantities']==[0,112]
    assert validate_result(s['result'])==s['result']
    review=create(s['result'],context(),trace(s['result'],s['extraction']));bundle=report_exports(review)
    assert json.loads(bundle['json'])==review and 'CAPSS공통 연료계수' in bundle['html']
    assert validate_review(json.loads(bundle['json']))==review
    sorted_result=json.loads(json.dumps(s['result'],sort_keys=True,ensure_ascii=False))
    assert validate_result(sorted_result)==s['result']
    assert 'kg/1000m³ LNG' in bundle['csv'].decode('utf-8-sig')
    assert 'capss_manual_vii' in bundle['html'] and '추가 효과 근거 필요' in bundle['html']
    assert any(row['근거구분'].startswith('CAPSS') for row in s['result']['rows'])


@pytest.mark.parametrize('revoke',['CAPSS 가정 사용하지 마','CAPSS 기본계수는 빼줘','연료 대용 시나리오 동의를 취소할게요'])
def test_decline_persists_through_budget_and_general_consent(revoke):
    r=resources();s=ask(new_state(),QUESTION,r);s=ask(s,GENERAL,r);s=ask(s,CONFIRM,r);assert s['result']
    s=ask(s,revoke,r)
    for text in ('예산1억원',GENERAL):s=ask(s,text,r)
    assert not s['result'] and s['fields']['inventory_proxy_basis']=='declined'
    assert s['fields']['sox_minimum_tonnes']==0 and s['fields']['nox_minimum_tonnes']==.2


def test_mock_provider_cannot_grant_inventory_consent_or_clear_the_sox_goal(monkeypatch):
    r=resources()
    monkeypatch.setattr(provider,'request_json',lambda *a,**k:dict(route='portfolio',updates=[
        dict(key='inventory_proxy_basis',value=CONFIRMED,quote='SOx'),dict(key='sox_minimum_tonnes',value=-1,quote='SOx가 늘지')]))
    s=respond(new_state(),QUESTION,r,use_llm=True,config=object(),today='2026-10-29')
    assert not s['result'] and s['fields'].get('inventory_proxy_basis') is None and s['fields']['sox_minimum_tonnes']==0


@pytest.mark.parametrize('phrase',['SOx가 늘지 않는 최소 공공지원금','황산화물이 증가하지 않는 정책 조합','SOx는 늘지 않는 방법'])
def test_attributive_nonincrease_condition_is_preserved(phrase):
    s=ask(new_state(),'서울 강남구3년간 NOx최소200kg을 줄이면서 '+phrase+'을 알려줘.',resources())
    assert s['fields']['sox_minimum_tonnes']==0 and s['fields']['nox_minimum_tonnes']==.2


@pytest.mark.parametrize('phrase',['SOx가 늘지 않는지는 모르겠어요','SOx가 늘지 않는다는 근거가 없어요'])
def test_uncertain_effect_statement_is_not_a_new_nonincrease_target(phrase):
    from clicomap.assistant.conversation_parse import local
    _,fields,_=local(phrase,resources()['regions'],today='2026-10-29')
    assert 'sox_minimum_tonnes' not in fields


def test_global_observed_only_still_revokes_the_inventory_proxy():
    r=resources();s=ask(new_state(),QUESTION,r);s=ask(s,GENERAL,r);s=ask(s,CONFIRM,r);assert s['result']
    s=ask(s,'실측 자료만 사용해줘',r)
    assert not s['result'] and s['fields']['evidence_preference']=='observed_only'
    assert s['fields'].get('inventory_proxy_basis') is None

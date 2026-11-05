from copy import deepcopy
import json
import pytest
from clicomap.assistant.conversation import new_state,respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.inventory_proxy_intake import CONFIRM
from clicomap.assistant.portfolio_parse import CONFIRM as GENERAL
from clicomap.assistant.feasibility_intake import SITE_DESIGN
from clicomap.assistant.interpretation import create as trace
from clicomap.reporting.municipal_brief import create,exports
from inventory_proxy_support import resources
from municipal_support import context


def ask(s,text,r):return respond(s,text,r,today='2026-10-29')


def test_ambiguous_mass_recheck_retains_other_conditions_and_replays_report():
    r=resources();s=ask(new_state(),'서울 강남구에서 1년 동안 NOx 200kg 목표와 SOx 비증가를 만족하는 정책이 가능한가요?',r)
    assert '감축 목표인지' in s['clarification']['prompt'] and s['fields']['sox_minimum_tonnes']==0
    s=ask(s,'200',r);assert not s['result'] and '감축 목표인지' in s['clarification']['prompt']
    s=ask(s,'NOx 200kg 배출량 상한으로 검토',r);assert not s['result'] and '기준 배출량' in s['clarification']['prompt']
    s=ask(s,'NOx 200kg 감축 목표로 검토',r)
    assert s['fields']['region']=='11680' and s['fields']['years']==1 and s['fields']['sox_minimum_tonnes']==0
    s=ask(s,CONFIRM,r);s=ask(s,GENERAL,r);assert s['result'],s['clarification']
    result=s['result'];d=result['document'];assert d['request']['goal'] is None and d['request']['budget_krw'] is None
    assert d['request']['minimum_tonnes']=={'NOx':.2,'SOx':0} and validate_result(result)==result
    review=create(result,context(),trace(result,s['extraction']));bundle=exports(review)
    assert json.loads(bundle['json'])==review and '대표' in bundle['html'] and 'CAPSS공통 연료계수' in bundle['html']


def test_feasibility_keeps_explicit_delay_and_physical_inputs_without_optimization_words():
    r=resources();s=ask(new_state(),'서울 강남구에서 2026-11-01부터 1년간 NOx 200kg 이상 줄이고 SOx 비증가인 정책이 가능한가요? 설치 준비는 0일입니다.',r)
    assert s['fields']['lead_days']==0
    s=ask(s,CONFIRM,r);s=ask(s,GENERAL,r)
    assert s['result']['document']['request']['lead_days']==0


def test_site_feasibility_requires_separate_scope_confirmation():
    r=resources();s=ask(new_state(),'서울 강남구에서 1년간 NOx 200kg 줄이고 SOx 비증가인 정책이 현실적으로 가능한가요?',r)
    assert SITE_DESIGN in s['clarification']['choices'] and not s['result']
    s=ask(s,GENERAL,r);assert SITE_DESIGN in s['clarification']['choices'] and not s['result']
    s=ask(s,SITE_DESIGN,r);assert s['fields']['feasibility_scope']=='scenario_confirmed' and CONFIRM in s['clarification']['choices']


def test_explicit_priority_changes_purpose_without_erasing_targets():
    r=resources();s=ask(new_state(),'서울 강남구에서 1년 NOx 100kg 이상 감축하고 SOx 비증가하는 조합이 가능한가요?',r)
    s=ask(s,'예산 1억원',r);s=ask(s,'NOx 우선',r)
    assert 'feasibility_mode' not in s['fields'] and s['fields']['portfolio_goal']=='NOx'
    assert s['fields']['nox_minimum_tonnes']==.1 and s['fields']['sox_minimum_tonnes']==0


def test_minimum_support_ambiguous_mass_is_not_replaced_by_other_species():
    r=resources();s=ask(new_state(),'서울 강남구 1년 NOx 200kg SOx 비증가 조건에서 필요한 최소 공공지원금을 계산해줘.',r)
    assert '감축 목표인지' in s['clarification']['prompt'] and not s['result']
    assert s['fields'].get('portfolio_goal')!='SOx' and s['fields']['sox_minimum_tonnes']==0
    s=ask(s,'NOx 200kg 감축 목표로 검토',r)
    assert s['fields']['nox_minimum_tonnes']==.2 and s['fields']['sox_minimum_tonnes']==0 and s['fields']['objective']=='min_cost'


def test_negative_mass_can_be_corrected_but_never_implicitly_reused():
    from clicomap.assistant.feasibility_intake import resolve_mass_role
    item=dict(kind='invalid_mass',field='nox_minimum_tonnes',species='NOx',amount=-100,unit='kg')
    assert resolve_mass_role(item,'감축 목표로 검토')['status']=='recheck'
    assert resolve_mass_role(item,'NOx 100kg 감축 목표로 검토')['tonnes']==.1


def test_mock_ai_cannot_invent_feasibility_scope_or_remove_nonincrease(monkeypatch):
    from clicomap.assistant import provider
    monkeypatch.setattr(provider,'request_json',lambda *a,**k:dict(route='portfolio',updates=[
        dict(key='feasibility_scope',value='scenario_confirmed',quote='현실적으로'),
        dict(key='released_nonincrease',value='SOx',quote='SOx 비증가')]))
    r=resources();s=respond(new_state(),'서울 강남구에서 NOx 200kg 줄이고 SOx 비증가인 정책이 현실적으로 가능한가요?',r,use_llm=True,config=object(),today='2026-10-29')
    assert not s['result'] and SITE_DESIGN in s['clarification']['choices']
    assert s['fields']['sox_minimum_tonnes']==0 and 'feasibility_scope' not in s['fields'] and 'released_nonincrease' not in s['fields']


@pytest.mark.parametrize('text',['SOx 비증가 조건 제외할까요?','SOx 비증가 조건을 빼도 되나요?'])
def test_question_does_not_silently_release_nonincrease(text):
    r=resources();s=ask(new_state(),'서울 강남구 1년 NOx 100kg 이상 감축하고 SOx 비증가 가능한가요?',r)
    s=ask(s,text,r);assert not s['result'] and s['fields']['sox_minimum_tonnes']==0


def test_explicit_release_is_visible_and_stronger_reduction_wins():
    r=resources();s=ask(new_state(),'서울 강남구 1년 NOx 100kg 이상 감축하고 NOx 비증가, SOx 비증가 가능한가요?',r)
    assert s['fields']['nox_minimum_tonnes']==.1 and s['fields']['sox_minimum_tonnes']==0
    s=ask(s,'SOx 비증가 조건 제외해줘',r)
    assert s['fields'].get('sox_minimum_tonnes') is None and s['fields']['released_nonincrease']=='SOx'
    s=ask(s,GENERAL,r);assert s['result'],s['clarification']
    assert 'SOx 비증가 조건' in s['result']['summary'] and 'SOx' not in s['result']['document']['request']['minimum_tonnes']

import json
import pytest
from clicomap.assistant.conversation import new_state,respond
from clicomap.assistant.portfolio_parse import CONFIRM,MENU
from clicomap.assistant.conversation_models import validate_result
from clicomap.reporting.conversation import exports
from clicomap.reporting.municipal_brief import create,exports as brief_exports,validate
from clicomap.planning.municipal_context import unavailable
from portfolio_support import resources

Q='서울 강남구에서 예산 1억원으로 향후 3년간 어떤 정책을 실행하면 NOx를 가장 많이 줄일 수 있어? 단일 정책과 조합을 비교해줘. 버스3대 보일러60대'


def calculated():
    r=resources();s=respond(new_state(),Q,r,today='2026-10-28')
    assert s['route']=='portfolio' and s['result'] is None and CONFIRM in s['clarification']['choices']
    s=respond(s,CONFIRM,r,today='2026-10-28');assert s['result'],s['clarification']
    return s,r


def test_declared_budget_and_assumed_capacity_are_separate():
    question='서울 강남구에서 공공지원금 예산 5억원으로 향후 3년간 어떤 정책을 실행하면 NOx를 가장 많이 줄일 수 있어? 단일 정책과 조합을 비교해줘'
    r=resources();s=respond(new_state(),question,r,today='2026-10-28')
    assert CONFIRM in s['clarification']['choices']
    s=respond(s,CONFIRM,r,today='2026-10-28')
    assert s['result'],s['clarification']
    d=s['result']['document']
    assert d['request']['budget_krw']==500_000_000
    assert d['request']['bus_capacity'] is None and d['request']['boiler_capacity'] is None
    assert all('가정' in p['capacity_basis'] for p in d['unit_response']['actions'])


def test_portfolio_shows_other_policy_calculators_without_transferring_its_support_budget():
    state,resources=calculated()
    asked=respond(state,'버스와 보일러 말고 더 다양한 정책은 있어?',resources,today='2026-10-28')
    assert asked['extraction']['read_only'] and asked['result']==state['result']
    content=asked['messages'][-1]['content']
    assert all(name in content for name in ('산업 집진시설·도로 청소','차량 운행제한','도료·용제','항만 육상전력'))
    industry=asked['clarification']['choices'][0]
    assert '직접 PM10' in industry and '1억원' not in industry
    next=respond(asked,industry,resources,today='2026-10-28')
    assert next['route']=='sector_pathway_setup' and next['fields']['sector_draft']['region']=='11680'
    assert 'budget' not in next['fields']['sector_draft'] and '총 사업비 예산' in next['clarification']['prompt']
    why=respond(state,'추천안의 배분 이유를 자세히 알려줘.',resources,today='2026-10-28')
    assert why['result']==state['result'] and why['extraction']['read_only']
    assert all(term in why['messages'][-1]['content'] for term in ('예산 잔액','지원예약액','감축 기여'))


def test_open_question_no_reduction_rate_and_followup_single_mix_budget():
    s,r=calculated();result=s['result'];assert validate_result(result)==result
    assert not any('reduction_pct' in k for k in s['fields'])
    assert result['document']['candidates'][0]['kind']=='combination'
    s=respond(s,'단일 정책만',r,today='2026-10-28')
    assert s['result']['document']['request']['allow_mix'] is False
    s=respond(s,'예산 1백만원, 조합 허용',r,today='2026-10-28')
    assert s['route']=='portfolio' and s['result']['document']['request']['budget_krw']==1_000_000
    assert s['result']['document']['candidates'][0]['quantities']==[0,1]
    s=respond(s,'직접 PM2.5 감축량 최대',r,today='2026-10-28')
    assert s['result']['document']['candidates'][0]['kind']=='baseline'
    s=respond(s,'보일러만 NOx 우선',r,today='2026-10-28')
    assert s['result']['document']['request']['bus_capacity']==0
    assert s['result']['document']['candidates'][0]['quantities']==[0,1]


@pytest.mark.parametrize('text',['버스 -3대','버스 3.5대','기간 이틀','NH3 최소 0톤','부산 남구에서 다시 계산'])
def test_invalid_or_unresolved_followup_does_not_keep_current_result(text):
    s,r=calculated();s=respond(s,text,r,today='2026-10-28')
    assert s['result'] is None and s['clarification']


def test_scope_and_missing_fields_are_clarified_without_invented_stock():
    r=resources()
    s=respond(new_state(),'서울 강남구에서 시비만 예산 1억원으로 3년 어떤 정책 조합이 NOx를 가장 많이 줄여?',r,today='2026-10-28')
    assert s['result'] is None and '공공지원금' in s['clarification']['prompt']
    s=respond(s,'공공지원금 합계로 비교',r,today='2026-10-28')
    assert CONFIRM in s['clarification']['choices']
    s=respond(s,CONFIRM,r,today='2026-10-28')
    assert s['result']['document']['request']['bus_capacity'] is None
    assert '가정' in s['result']['document']['unit_response']['actions'][0]['capacity_basis']
    s=respond(new_state(),'서울 강남구에서 3년 예산 1억원 정책 조합으로 운행제한과 보일러를 비교하고 NOx 우선',r,today='2026-10-28')
    assert MENU in s['clarification']['choices']


def test_exports_keep_partial_effects_gaps_replay_and_unavailable_history():
    s,_=calculated();result=s['result'];bundle=exports(result)
    assert json.loads(bundle['json'])==result and '부분 효과' in bundle['html'] and '필요한 자료' in bundle['html']
    review=create(result,unavailable('11680','합성 시험: 관측 자료 없음'))
    assert validate(json.loads(json.dumps(review)))==review
    b=brief_exports(review);assert json.loads(b['json'])==review
    assert brief_exports(json.loads(b['json']))==b
    assert '지정 실행량' in b['html'] or '실행량' in b['html']
    assert '표시 수치는 읽기 위해 반올림' in b['html']
    assert '3.7629098180953715' not in b['html'].split('<details>')[0]
    assert '관측 자료 없음' in b['html'] and '알려진 구성' in b['html']
    assert 'NH3' in b['csv'].decode('utf-8-sig')


def test_llm_cannot_invent_activity_capacity_or_proxy_consent(monkeypatch):
    from clicomap.assistant.conversation_parse import llm_patch
    from clicomap.assistant import provider
    monkeypatch.setattr(provider,'request_json',lambda *args,**kwargs:dict(route='portfolio',updates=[
        dict(key='bus_capacity',value=99,quote='정책 비교'),
        dict(key='daily_km',value=99,quote='정책 비교'),
        dict(key='portfolio_basis',value='references_confirmed',quote='정책 비교')]))
    route,fields=llm_patch('정책 비교',{},resources()['regions'],object())
    assert route=='portfolio' and fields=={}

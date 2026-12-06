"""Preserve novice constraints through clarification into native calculations."""
import json
import pytest
from clicomap.assistant.conversation import new_state,respond,exports
from clicomap.assistant.conversation_parse import local
from clicomap.assistant.portfolio_parse import CONFIRM
from portfolio_support import resources


def ask(s,q,r):return respond(s,q,r,today='2026-10-29')


@pytest.mark.parametrize('goal_phrase',[
    'NOx 감축 효과를 가장 크게 내는',
    '질소산화물 저감 효과가 가장 큰',
])
@pytest.mark.parametrize('use_llm',[False,True])
def test_first_question_starts_reduction_review_with_inferred_objective(monkeypatch,goal_phrase,use_llm):
    from clicomap.assistant import provider
    from clicomap.dashboard.policy_workbench import context_facts

    quote=goal_phrase.rsplit(' 내는',1)[0]
    monkeypatch.setattr(provider,'request_json',lambda *a,**k:dict(route='portfolio',updates=[
        dict(key='objective',value='max_reduction',quote=quote),
    ]))
    question=(f'강남구에서 {goal_phrase} 지원 조합을 보고 싶어요. '
              '3년간 공공지원 예산은 1억 원이고 경유버스 배출저감장치는 최대 3대, '
              '보일러는 최대 60대까지 지원할 수 있어요.')
    r=resources()
    state=respond(None,question,r,use_llm=use_llm,config=object(),today='2026-10-29')
    assert CONFIRM in state['clarification']['choices'],state['clarification']
    assert not state.get('pending_recheck')
    assert state['fields']['objective']=='max_reduction'
    facts=dict(context_facts(state,r['regions']))
    assert facts['검토 목표']=='NOx 감축량 최대'
    assert facts['예산']=='100 백만 원'
    assert facts['후보 물량 상한']=='버스 3대 · 보일러 60대'
    if use_llm:
        assert any(p['key']=='objective' and p['status']=='accepted' for p in state['extraction']['proposals'])
    state=ask(state,CONFIRM,r)
    assert state['result'],state['clarification']
    document=state['result']['document']
    request=document['request']
    assert request['goal']=='NOx' and request['mode']=='max_reduction'
    assert request['years']==3 and request['budget_krw']==100_000_000
    assert request['bus_capacity']==3 and request['boiler_capacity']==60
    assert document['candidates']
    for row in document['candidates']:
        assert row['public_cost_krw']<=request['budget_krw']
        assert row['quantities'][0]<=request['bus_capacity']
        assert row['quantities'][1]<=request['boiler_capacity']


def test_maximum_effect_for_two_pollutants_still_asks_which_to_rank():
    question=('서울 강남구에서 NOx와 PM2.5 감축 효과를 가장 크게 내는 지원 조합을 보고 싶어요. '
              '3년간 공공지원 예산은 1억 원, 경유버스 저감장치는 최대 3대, 보일러는 최대 60대입니다.')
    state=ask(None,question,resources())
    assert state['fields'].get('portfolio_goal') is None
    assert state['result'] is None
    assert CONFIRM not in state['clarification']['choices']


def test_first_question_retains_cap_on_devices_to_fit_to_buses():
    question=('강남구에서 3년 동안 경유버스에 배출저감장치를 최대 3대 달고 LNG 보일러는 최대 40대까지 지원할 수 있습니다. '
              '두 사업에 쓰는 공공지원금이 6천만 원 이하이고 3년 누적 질소산화물(NOx) 순감축량이 1톤 이상인 조합 중 '
              '공공지원금이 가장 적게 드는 조합을 찾아 주세요. 의회 보고에 쓸 수 있도록 사업별 대수와 예상 감축량, 계산 근거도 알려 주세요.')
    state=ask(None,question,resources())
    assert state['fields']['bus_capacity']==3
    assert state['fields']['boiler_capacity']==40
    assert state['fields']['nox_minimum_tonnes']==1
    assert CONFIRM in state['clarification']['choices']


def test_spending_amount_and_next_year_are_not_discarded():
    r=resources();s=ask(new_state(),'서울 강남구에서 내년 미세먼지 사업에 5억원을 쓸 수 있다면 어디가 가장 효과적일까요?',r)
    assert s['route']=='portfolio'
    assert s['fields']['budget_million']==500 and s['fields']['start']=='2027-01-01'
    s=ask(s,'3년입니다',r);s=ask(s,'NOx 감축량 최대',r)
    assert CONFIRM in s['clarification']['choices']
    s=ask(s,CONFIRM,r);assert s['result'],s['clarification']
    request=s['result']['document']['request']
    assert request['budget_krw']==500_000_000 and request['years']==3 and request['start']=='2027-01-01'
    assert json.loads(exports(s['result'])['json'])==s['result']


def test_korean_minimum_cost_target_survives_natural_followups():
    r=resources();s=ask(new_state(),'질소산화물 최소 100kg을 가장 저렴하게 줄이고 싶어요.',r)
    assert s['route']=='portfolio' and s['fields']['nox_minimum_tonnes']==.1
    s=ask(s,'서울 강남구에서 3년입니다.',r);s=ask(s,'예산 오천만원입니다.',r)
    assert s['fields']['years']==3 and s['fields']['budget_million']==50
    s=ask(s,CONFIRM,r);assert s['result'],s['clarification']
    req=s['result']['document']['request']
    assert req['mode']=='min_cost' and req['minimum_tonnes']=={'NOx':.1}


def test_no_increase_is_a_joint_constraint_not_a_zero_emission_estimate():
    r=resources();s=ask(new_state(),'NOx는 최소200kg 줄이고 SOx는 늘지 않게 할 수 있는 조합이 있나요?',r)
    assert s['route']=='portfolio' and s['fields']['nox_minimum_tonnes']==.2 and s['fields']['sox_minimum_tonnes']==0
    for q in ['서울 강남구에서3년입니다.','예산1억원','NOx 우선',CONFIRM]:s=ask(s,q,r)
    assert not s['result'] and '근거' in s['clarification']['prompt']
    assert s['fields']['sox_minimum_tonnes']==0


def test_public_limit_and_total_cost_display_are_separate_requests():
    r=resources();s=ask(new_state(),'서울 강남구에서3년간 NOx를 줄일 정책 조합을 비교해줘. 공공지원금은5천만원까지만 쓰고 총사업비는 따로 보여주세요.',r)
    assert s['fields']['budget_million']==50 and s['fields']['budget_scope']=='public_support_reserve'
    assert s['fields']['cost_detail']=='total_project_breakdown'
    s=ask(s,'NOx 우선',r);s=ask(s,CONFIRM,r);assert s['result'],s['clarification']
    assert s['result']['document']['request']['budget_krw']==50_000_000
    assert any(i['label']=='총사업비 별도 표시 요청' and '추가 자료' in i['value'] for i in s['result']['inputs'])


def test_applicants_are_not_treated_as_verified_installations_or_planned_hundred():
    from clicomap.assistant.structured_retry import checklist
    from clicomap.reporting.calculation_record import build

    r=resources();s=ask(new_state(),'보일러 100대를 지원하려고 했는데 신청이 40가구밖에 안 되면 결과가 얼마나 달라지나요?',r)
    assert s['fields']['boiler_quantity']==100 and s['fields']['boiler_applicants']==40
    retries={spec.key:value for spec,value,_ in checklist(s,r['regions'])}
    assert retries['boiler_planned_quantity']==100 and retries['boiler_quantity'] is None
    assert not s['result'] and '신청 가구' in s['clarification']['prompt']
    s=ask(s,'서울 강남구에서3년입니다.',r)
    assert not s['result'] and s['pending_recheck']['keys']==['boiler_quantity']
    s=ask(s,'지원 적격 보일러 정확히40대의 효과로 검토',r)
    assert CONFIRM in s['clarification']['choices']
    s=ask(s,CONFIRM,r);assert s['result'],s['clarification']
    assert s['result']['document']['request']['boiler_quantity']==40
    assert s['result']['document']['request']['bus_quantity']==0
    assert any(i['label']=='신청 가구 수' and i['value']==40 for i in s['result']['inputs'])
    result=s['result'];doc=result['document']
    assert doc['request']['boiler_planned_quantity']==100 and s['fields']['boiler_execution_stage']=='eligible'
    assert doc['uptake_comparison']['public_cost_change_krw']==-36_000_000
    replay=json.loads(exports(result)['json'])
    inputs,equations,outputs=build(replay)
    assert any('40 − 100' in row.expression and '−36,000,000' in row.expression.replace('-','−') for row in equations)
    assert any('60,000,000 → 확인 24,000,000' in row.expression for row in outputs)
    s=ask(s,'당초 계획만 120대로 바꿔줘.',r)
    assert s['result']['document']['request']['boiler_planned_quantity']==120
    assert s['result']['document']['request']['boiler_quantity']==40
    s=ask(s,'실제 신청이20가구예요',r)
    assert not s['result'] and s['fields']['uptake_basis']=='needs_recheck'
    assert s['fields']['boiler_planned_quantity']==120 and 'boiler_execution_stage' not in s['fields']
    s=ask(s,'실제 설치 완료는 18대입니다.',r)
    assert s['fields']['boiler_execution_stage']=='installed'
    assert s['result']['document']['request']['boiler_quantity']==18 and s['result']['document']['request']['boiler_planned_quantity']==120


def test_full_boiler_intake_keeps_reported_installation_and_original_plan_separate():
    r=resources()
    s=ask(new_state(),'서울 강남구에서 3년 동안 보일러 당초 계획 100대, 신청 40가구, 실제 설치 완료는 32대입니다. 비용과 NOx 감축량이 얼마나 달라져요?',r)
    assert s['route']=='portfolio'
    assert s['fields']['boiler_planned_quantity']==100 and s['fields']['boiler_quantity']==32
    assert s['fields']['boiler_applicants']==40 and s['fields']['boiler_execution_stage']=='installed'
    assert CONFIRM in s['clarification']['choices']
    s=ask(s,CONFIRM,r)
    assert s['result']['document']['uptake_comparison']['boiler_change']==-68


def test_boiler_intake_provider_checks_the_roles_before_applying_a_correction(monkeypatch):
    from clicomap.assistant import provider

    calls=[]
    accept=True
    def select(_system,payload,_schema,**_kwargs):
        items=payload['source_inputs']
        calls.append({item['key']:item['value'] for item in items})
        return dict(input_ids=[item['id'] for item in items] if accept else ['unoffered'])

    monkeypatch.setattr(provider,'request_json',select)
    config=provider.connection('https://api.groq.com/openai/v1','openai/gpt-oss-120b','sample')
    r=resources()
    text='서울 강남구에서 3년 동안 보일러 100대를 지원하려고 했는데 신청이 40가구밖에 안 되면 결과가 얼마나 달라지나요?'
    state=respond(None,text,r,use_llm=True,config=config,today='2026-10-29')
    assert calls[-1]['boiler_planned_quantity']==100 and calls[-1]['boiler_applicants']==40
    assert 'boiler_quantity' not in calls[-1] and not state['result']
    accept=False
    after=respond(state,'실제 설치 완료는 32대입니다.',r,use_llm=True,config=config,today='2026-10-29')
    assert 'boiler_execution_stage' in calls[-1] and after['fields']==state['fields']
    assert after['extraction']['interpreter']=='llm_rejected' and not after['result']


def test_plan_quantity_can_be_an_explicit_hypothesis_instead_of_actual_uptake():
    r=resources();s=ask(new_state(),'서울 강남구에서3년 동안 보일러100대 계획인데 신청40가구라 효과가 궁금해요.',r)
    assert not s['result']
    s=ask(s,'보일러 정확히100대 설치 계획을 가정해 계산',r)
    s=ask(s,CONFIRM,r);assert s['result'],s['clarification']
    assert s['result']['document']['request']['boiler_quantity']==100
    assert s['fields']['uptake_basis']=='planned_scenario'


def test_applicant_recheck_also_limits_budget_optimization_capacity():
    r=resources();s=ask(new_state(),'서울 강남구에서3년 예산1억원으로 보일러만 NOx 감축량 최대. 보일러 최대100대 가능하지만 신청40가구입니다.',r)
    assert not s['result'] and s['pending_recheck']['keys']==['boiler_capacity']
    s=ask(s,'지원 적격 보일러 최대40대까지만 비교',r)
    s=ask(s,CONFIRM,r);assert s['result'],s['clarification']
    assert s['result']['document']['request']['boiler_capacity']==40
    assert all(p['quantities'][1]<=40 for p in s['result']['document']['candidates'])


@pytest.mark.parametrize('q',[
    '서울 강남구에서1.5년간 정책을 비교해주세요.',
    '서울 강남구에서1.5일간 차량 규제 효과를 알려주세요.',
    '서울 강남구에서1년 반 동안 정책을 비교해주세요.',
])
def test_fractional_period_does_not_become_the_last_digit_or_whole_year(q):
    r=resources();s=ask(new_state(),q,r)
    assert not s['result'] and '기간' in s['clarification']['prompt']
    assert not {'years','days'}&s['fields'].keys()
    assert s['fields']['region']=='11680' and s.get('pending_recheck')


def test_range_asks_for_limit_without_losing_other_valid_conditions():
    r=resources();s=ask(new_state(),'서울 강남구에서3년간 정책 조합으로 NOx를 줄이려는데 예산5억원에서10억원 사이예요.',r)
    assert not s['result'] and s['fields']['years']==3 and s['fields']['region']=='11680'
    assert 'budget_million' not in s['fields']
    s=ask(s,'상한10억원으로',r)
    assert s['fields']['budget_million']==1000 and s['fields']['years']==3


def test_unit_price_is_not_a_total_budget_and_vehicle_word_does_not_invent_voc_program():
    r=resources()
    _,f,_=local('보일러 지원금은 가구당60만원으로 계획해주세요.',r['regions'])
    assert 'budget_million' not in f
    _,f,_=local('예산5천만원, 보일러는 가구당60만원 지원해주세요.',r['regions'])
    assert f['budget_million']==50
    _,f,_=local('자동차2부제를3일 실시하면 NOx와 초미세먼지가 얼마나 줄까요?',r['regions'])
    assert 'voc_program' not in f


def test_city_district_alias_and_ambiguous_or_whole_city_scope():
    rs=[dict(code='47111',name='경상북도 포항시 남구'),dict(code='31140',name='울산광역시 남구'),
        dict(code='41610',name='경기도 광주시'),dict(code='41111',name='경기도 수원시 장안구'),dict(code='41113',name='경기도 수원시 권선구')]
    _,f,issues=local('포항 남구 제철소 집진기를 비교해주세요.',rs)
    assert not issues and f['region']=='47111'
    _,f,issues=local('광주시에서 3년간 대기질을 개선해주세요.',rs)
    assert 'region' not in f and '광주광역시' in issues[0]
    assert local('경기도 광주시에서 검토',rs)[1]['region']=='41610'
    _,f,issues=local('수원시 전체에 예산20억원으로 검토',rs)
    assert 'region' not in f and '시 전체 집계' in issues[0] and f['budget_million']==2000


@pytest.mark.parametrize('q,context',[
    ('병원과 요양시설 주변을 우선 보호하는 정책 조합을 추천해주세요. 예산은3억원입니다.','health'),
    ('지역 간 불평등을 줄이는 목적이라면 가장 많은 톤을 줄이는 정책과 추천이 달라지나요?','equity'),
    ('보조금은 지출이지만 사회 전체 비용은 아니라는데 이중 계산하지 않고 비교해주세요.','social_cost'),
    ('서울 강남구에서 지난3년 미세먼지 추이를 보고 정책을 추천해주세요.','observations'),
])
def test_non_emission_objectives_are_not_silently_replaced_by_maximum_tonnes(q,context):
    r=resources();s=ask(new_state(),q,r)
    assert s['fields']['decision_context']==context and not s['result']
    if context=='observations':assert 'years' not in s['fields']
    for update in ['서울 강남구에서1년입니다.','예산1억원','NOx 감축량 최대',CONFIRM]:
        s=ask(s,update,r)
        assert not s['result'] and s['fields']['decision_context']==context
    s=ask(s,'배출량 기준으로만 별도 검토할게요',r)
    assert s['fields']['decision_context']=='emissions_only'


def test_social_cost_followup_explains_taxes_and_transfers_without_clearing_context():
    r = resources()
    first = ask(None, '서울 구로구입니다. 집진기 사업이 공공비와 업체 자부담으로 추진됩니다. '
                '사회적 비용 편익 평가에서 보조금을 어떻게 처리하나요?', r)
    assert first['fields']['decision_context'] == 'social_cost'

    followup = ask(first, '세금과 이전지출은 구분해주세요.', r)
    assert followup['fields'] == first['fields'] and not followup['result']
    reply = followup['messages'][-1]['content']
    assert all(term in reply for term in ('부가가치세', '환급액', '보조금', '자원비용', 'pimac.kdi.re.kr'))
    assert not followup['clarification']['choices']

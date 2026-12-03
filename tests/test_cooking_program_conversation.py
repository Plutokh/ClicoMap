from copy import deepcopy

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.grounded_reply import applied_ai_inputs
from clicomap.reporting.calculation_record import build as record
from clicomap.reporting.conversation import exports
from clicomap.reporting.cooking_program_record import summary_columns
from clicomap.reporting.model_implementation import FORMULA_READINGS, METHODS, source_excerpt


REGIONS = {'regions':[{'name':'서울특별시 중구','code':'11140'},{'name':'부산광역시 중구','code':'26110'}]}
INTRO = '서울 중구입니다. 골목 숯불구이 음식점 16곳에 저감장치를 지원하려고 합니다. '
BUDGET = INTRO+'지원금 9천만원으로 기름연기 집진기를 몇 곳까지 달 수 있을까요?'
KEEP = '조리기구는 교체하지 않는 안입니다.'
SOURCE = '2026년 서울시 공고 기준에 전기집진+촉매 문헌 단가 적용.'
ASK_EFFECT = INTRO+'대상 점포가 주말 장사가 많은 곳으로 바뀌면 총배출 감소가 얼마나 달라져요?'
ASK_AIR = INTRO+'덕트에서 재는 수치와 보행자 높이에서 잰 농도를 어떻게 같이 해석하나요?'
ASK_SPLIT = INTRO+'장치 보조금, 점주 필터비, 주민 노출을 따로 표시해주세요.'
EFFECT = ('PM2.5 일반 대상 평일 조리시간 연 1200시간, 일반 대상 주말 연 300시간, '
          '주말형 평일 연 800시간, 주말형 주말 연 700시간. 평일 발생률 20g/시간, 주말 발생률 40g/시간. '
          '후드 포집률 80%, 덕트 전달률 90%, 기존 집진 장치 없음, 새 장치 질량 제거율 75%.')
AIR = '덕트 입구 20mg/m³, 덕트 출구 5mg/m³. 보행자 높이 시행 전 30µg/m³, 보행자 높이 시행 후 25µg/m³.'
DUCT_START = '서울 중구 숯불 직화구이 음식점 집진기를 달면 덕트 감축량이 얼마나 될까요? 국내 연구 배출계수로 계산해 주세요.'
DUCT_ACTIVITY = '돼지 생구이입니다. 배출 비교 5곳, 점포당 연간 원육 조리량 2톤이에요.'


def _send(state,text,**kwargs):
    return respond(state,text,REGIONS,today='2026-11-18',**kwargs)


def _run(*questions,**kwargs):
    state=None
    for question in questions:
        state=_send(state,question,**kwargs)
    return state


def _trace(state):
    return state['result']['document']['trace']


@pytest.mark.parametrize(('question','word'),[(BUDGET,'공공지원금'),(ASK_EFFECT,'조리시간'),(ASK_AIR,'덕트'),(ASK_SPLIT,'필터비')])
def test_original_four_questions_select_correct_food_service_context(question,word):
    state=_send(None,question)
    assert state['route']=='cooking_program'
    assert state['fields']['region']=='11140'
    assert state['fields']['eligible']==16
    assert word in state['messages'][-1]['content']


def test_public_grant_needs_reference_choice_and_separates_owner_operations():
    state=_run(BUDGET,KEEP)
    assert '공고 기준' in state['clarification']['prompt']
    assert not state['result']
    state=_send(state,SOURCE)
    cost=_trace(state)['cost']
    assert (cost['grant'], cost['count'], cost['balance'], cost['owner'])==(18_000_000,5,0,2_000_000)
    assert cost['reference']['paid_invoice_available'] is False
    state=_send(state,'점주 필터비 월 20만원입니다.')
    cost=_trace(state)['cost']
    assert (cost['filter_y'],cost['filter_total'],cost['spent']) == (2_400_000,12_000_000,90_000_000)
    assert '점주 필터비 **2,400,000원/년**' in state['result']['summary']
    inputs, equations, outputs = ('\n'.join(row.expression for row in column) for column in record(state['result']))
    assert '상한 36,000,000원' in inputs
    assert 'min(16, ⌊90,000,000 ÷ 18,000,000⌋) = 5 곳' in equations
    assert '5 × 2,400,000 = 12,000,000 원/년' in equations
    assert '12,000,000 원/년' in outputs


def test_custom_quotes_and_funding_scope_never_share_a_denominator():
    state=_run(BUDGET,SOURCE,'점포당 인정 설치비 5천만원.')
    cost=_trace(state)['cost']
    assert (cost['grant'],cost['count'],cost['owner'],cost['balance']) == (36_000_000,2,14_000_000,18_000_000)
    assert cost['reference'] is None
    state=_send(state,'구비만 900만원, 점포당 구비 300만원으로 바꿔줘.')
    cost=_trace(state)['cost']
    assert cost['count']==3 and cost['covered']==3_000_000 and cost['grant']==36_000_000
    state=_send(state,'총사업비 9천만원.')
    assert _trace(state)['cost']['count'] is None
    assert '전체 공공지원금인지 구비만인지' in state['clarification']['prompt']
    state=_send(state,'전체 공공지원금입니다.')
    assert _trace(state)['cost']['count'] == 2


def test_activity_uses_existing_mass_model_and_updates_weekend_target_delta():
    state=_run(BUDGET,KEEP,SOURCE,ASK_EFFECT)
    assert '조리시간과 집진 조건' in state['result']['summary']
    assert '감축량 계산 전 확인' in record(state['result'])[1][0].label
    state=_send(state,EFFECT)
    result=state['result']
    trace=_trace(state)
    assert trace['effects']['base']['kg']==pytest.approx(97.2)
    assert trace['effects']['weekend']['kg']==pytest.approx(118.8)
    assert result['document']['selection_change']==pytest.approx(21.6)
    steps='\n'.join(x.expression for x in record(result)[1])
    assert '5 × (1,200 × 20 + 300 × 40) ÷ 1,000 = 180 kg/년' in steps
    assert '118.8 − 97.2 = 21.6 kg/년' in steps
    state=_send(state,'주말형 주말 조리시간 연 600시간으로 변경해줘.')
    assert state['result']['document']['selection_change']==pytest.approx(10.8)
    state=_send(state,'PM10으로 바꿔주세요.')
    assert not _trace(state)['effects'] and 'weekend_rate' not in state['fields']
    assert state['fields']['weekend_weekend_hours']==600


def test_observations_and_user_pairs_are_reported_in_different_units():
    state=_run(ASK_AIR)
    assert _trace(state)['observed']['result']['selected_pairs']==10
    assert _trace(state)['observed']['result']['mean_published_device_concentration_reduction_pct']==pytest.approx(75.09)
    state=_send(state,AIR)
    trace=_trace(state)
    assert (trace['duct'],trace['street'])==(75,5)
    assert not trace['effects']
    result=state['result']
    _, eq, out = ('\n'.join(row.expression for row in column) for column in record(result))
    assert '(1 − 5 ÷ 20) × 100 = 75 %' in eq
    assert '30 − 25 = 5 µg/m³' in eq
    assert '5 µg/m³' in out
    assert '주민 노출을 보려면' in state['messages'][-1]['content']


@pytest.mark.parametrize('question', [
    '점포당 공공지원금 6천만원.', '설치 예산 900.',
    '대안 분석 점포 6곳으로 바꿔줘.', '점포당 보조금 1800만원에서 900만원.',
])
def test_ambiguous_and_conflicting_inputs_leave_old_analysis_untouched(question):
    previous=_run(BUDGET,SOURCE)
    after=_send(previous,question)
    assert after['fields']==previous['fields']
    assert after['clarification']
    assert after['result']['seal']==previous['result']['seal']
    assert after['view_request']=='대화'


def test_report_download_and_saved_record_use_same_results():
    result=_run(BUDGET,SOURCE,ASK_EFFECT,EFFECT)['result']
    validate_result(result)
    report=exports(result)
    assert '설치 지원과 점주 부담' in report['html']
    assert '2026년 서울시 음식점 방지시설 설치 지원 공고' in report['html']
    assert '조리시간별 질량 흐름' in report['csv'].decode('utf-8-sig')
    for stage, reading in zip(METHODS['cooking_program'].stages,FORMULA_READINGS['cooking_program'],strict=True):
        assert reading
        for path,function in stage.functions:
            assert source_excerpt(path,function)[1]
    wrong=deepcopy(result)
    wrong['metrics'][0]['value']=18
    with pytest.raises(ValueError):
        validate_result(wrong)


def test_grounded_provider_rejection_never_commits_new_values(monkeypatch):
    accepted=True

    def provider_response(prompt,payload,schema,**kwargs):
        values=payload['source_inputs']
        assert all(row['quote'] in payload['question'] for row in values)
        return {'input_ids':[row['id'] for row in values] if accepted else []}

    monkeypatch.setattr(provider,'request_json',provider_response)
    config=provider.Connection('https://api.groq.com/openai/v1','demo-model','example-key')
    before=_run(BUDGET,SOURCE,use_llm=True,config=config)
    assert applied_ai_inputs(before)==2
    accepted=False
    after=_send(before,'전체 공공 예산 7천만원으로 바꿔줘.',use_llm=True,config=config)
    assert after['fields']==before['fields']
    assert after['extraction']['interpreter']=='llm_rejected'
    assert after['result']['seal']==before['result']['seal']


def test_target_count_after_equipment_name_and_long_term_costs_remain_distinct():
    state=_send(None,'서울 중구에서 음식점 숯불구이 연기 저감장치를 25곳에 지원하면 그 골목과 도시 전체 영향이 어떻게 달라요?')
    assert state['fields']['eligible']==25
    assert state['result']['document']['focus']=='농도 근거'
    state=_send(state,'식당 조리매연 저감 사업의 장치 수명이 7년 대신 4년이라면 현재가치는 어떻게 달라져요?')
    assert state['route']!='cooking_program'


RESTAURANT_REGIONS = {'regions': [
    {'name':'경기도 수원시 장안구','code':'41111'}, {'name':'경기도 수원시 팔달구','code':'41115'},
    {'name':'경기도 양주시','code':'41630'}, {'name':'경기도 포천시','code':'41650'},
    {'name':'경기도 의정부시','code':'41150'}, {'name':'경기도 구리시','code':'41310'}, {'name':'경기도 의왕시','code':'41430'},
]}
RESTAURANT_BUDGET = '2026년 {city} 음식점 미세먼지·악취 방지시설 공고 기준으로 공공지원 예산 1억원이면 몇 곳 지원 가능해?'


def _notice_send(state, text, today='2026-11-21', **kwargs):
    return respond(state, text, RESTAURANT_REGIONS, today=today, **kwargs)


def test_suwon_notice_uses_recruitment_quota_and_total_cost_ceiling():
    first = _notice_send(None, RESTAURANT_BUDGET.format(city='수원시'))
    assert not first['result']
    assert first['clarification']['choices']==['2026년 2차 공고 기준']
    state = _notice_send(first, '2026년 2차 공고 기준')
    cost = _trace(state)['cost']
    assert (cost['grant'],cost['count'],cost['balance'])==(32_400_000,1,67_600_000)
    assert cost['owner'] is None and cost['installation'] is None
    result = state['result']
    validate_result(result)
    equations = [row.expression for row in record(result)[1]]
    assert '⌊36,000,000 × 90%⌋ = 32,400,000 원/곳' in equations
    assert 'min(1, ⌊100,000,000 ÷ 32,400,000⌋) = 1 곳' in equations
    with_quote = _notice_send(state,'점포당 인정 설치비 2천만원이면?')
    assert (_trace(with_quote)['cost']['grant'],_trace(with_quote)['cost']['owner'])==(18_000_000,2_000_000)
    assert _trace(with_quote)['cost']['count']==1


def test_yangju_notice_amendment_preserves_budget_and_does_not_inherit_quota():
    first = _notice_send(None, RESTAURANT_BUDGET.format(city='양주시').replace('공고 기준','최초 공고 기준'))
    assert (_trace(first)['cost']['grant'], _trace(first)['cost']['count'])==(27_000_000,3)
    assert _trace(first)['cost']['announced']==4
    later = _notice_send(first, '변경 공고 기준으로 바꿔줘')
    cost = _trace(later)['cost']
    assert (cost['grant'],cost['count'],cost['budget'],cost['balance'])==(36_000_000,2,100_000_000,28_000_000)
    assert cost['announced'] is None and cost['eligible'] is None and cost['filter_y'] is None
    validate_result(later['result'])
    assert '⌊100,000,000 ÷ 36,000,000⌋ = 2 곳' in [row.expression for row in record(later['result'])[1]]
    earlier = _notice_send(None, RESTAURANT_BUDGET.format(city='양주시').replace('공고 기준','변경 공고 기준'),today='2026-09-30')
    assert earlier['result'] is None and '검토 시점 이후' in earlier['clarification']['prompt']
    mismatch = _notice_send(later, '2027년으로 바꿔줘')
    assert mismatch['result'] is None and '확보하지 못했습니다' in mismatch['clarification']['prompt']


def test_local_restaurant_notice_does_not_default_funding_scope_or_transfer_to_other_city():
    prompt = RESTAURANT_BUDGET.format(city='양주시').replace('공고 기준','변경 공고 기준')
    unknown = _notice_send(None,prompt.replace('공공지원 예산','총사업비'))
    assert _trace(unknown)['cost']['count'] is None
    assert '전체 공공지원금인지 구비만인지' in unknown['clarification']['prompt']
    other = _notice_send(None,prompt.replace('양주시','포천시'))
    assert other['result'] is None and '확보하지 못했습니다' in other['clarification']['prompt']


@pytest.mark.parametrize(('city','round_id','pool','count','unit'),[
    ('의정부시',1,64_800_000,2,32_400_000), ('의정부시',2,32_580_000,1,32_580_000),
    ('구리시',1,32_400_000,1,32_400_000), ('구리시',2,32_400_000,1,32_400_000),
    ('의왕시',1,32_400_000,1,32_400_000),
])
def test_gyeonggi_notice_supplies_exact_round_pool_and_labels_equal_allocation(city,round_id,pool,count,unit):
    question = f'2026년 {city} 음식점 미세먼지·악취 방지시설 {round_id}차 공고로 몇 곳을 지원할 수 있어요?'
    state = _notice_send(None,question)
    cost = _trace(state)['cost']
    assert (cost['public_budget'],cost['budget'],cost['count'],cost['grant'])==(pool,pool,count,unit)
    assert cost['installation'] is None and cost['owner'] is None and cost['filter_y'] is None
    assert cost['grant_basis']=='notice_allocation_proxy' and state['clarification'] is None
    assert '균등 배분 가정' in state['result']['summary']
    validate_result(state['result'])
    equations = [row.expression for row in record(state['result'])[1]]
    assert f'min(36,000,000, ⌊{pool:,} ÷ {count}⌋) = {unit:,} 원/곳' in equations


def test_food_grant_round_changes_budget_and_user_quote_overrides_equal_allocation():
    question = RESTAURANT_BUDGET.format(city='의정부시').replace('공고 기준','1차 공고 기준')
    initial = _notice_send(None,question)
    cost = _trace(initial)['cost']
    assert (cost['budget'],cost['count'])==(64_800_000,2)
    assert 'min(100,000,000, 64,800,000) = 64,800,000 원' in [r.expression for r in record(initial['result'])[1]]
    second = _notice_send(initial,'2차 공고 기준으로 바꿔줘')
    cost = _trace(second)['cost']
    assert second['fields']['budget']==100_000_000 and (cost['budget'],cost['count'])==(32_580_000,1)
    quote = _notice_send(second,'점포당 인정 설치비 2천만원이면?')
    cost = _trace(quote)['cost']
    assert (cost['grant'],cost['owner'],cost['balance'])==(18_000_000,2_000_000,14_580_000)
    unknown = _notice_send(None,question.replace('공공지원 예산','총사업비'))
    assert _trace(unknown)['cost']['count'] is None
    assert '전체 공공지원금인지 구비만인지' in unknown['clarification']['prompt']
    unmatched = _notice_send(None,question.replace('의정부시','의왕시').replace('1차','2차'))
    assert unmatched['result'] is None


def test_research_mass_uses_separate_boundary_and_only_asks_unresolved_inputs():
    from clicomap.planning.cooking_duct_reference import SOURCE

    state=_run(DUCT_START)
    assert not state['result'] and '한 가지 원육' in state['clarification']['prompt']
    state=_send(state,DUCT_ACTIVITY)
    result=state['result']
    assert result['document']['focus']=='덕트 질량과 감축'
    assert '포집률' not in state['clarification']['prompt']
    assert '제거율이 적용되는 물질' in state['clarification']['prompt']
    assert [row['inlet'] for row in _trace(state)['duct_reference']['rows']] == pytest.approx([78.2,81.9])
    state=_send(state,'PM2.5 기준입니다. 기존 집진 장치 없음, 새 집진기 질량 제거율 75%.')
    assert state['result'] and not state['clarification']
    assert _trace(state)['duct_reference']['rows'][0]['change']==pytest.approx(58.65)
    assert _trace(state)['duct_reference']['rows'][1]['change'] is None
    validate_result(state['result'])
    answer = _send(state,'후드 포집률 50%, 덕트 전달률 30%.')
    assert _trace(answer)['duct_reference']==_trace(state)['duct_reference']
    steps='\n'.join(row.expression for row in record(answer['result'])[1])
    assert '10,000 × 7.82 ÷ 1,000 = 78.2 kg/년' in steps
    assert '78.2 × (75% − 0%) = 58.65 kg/년' in steps
    assert SOURCE['url'].replace('&','&amp;') in exports(answer['result'])['html']
    changed=_send(state,'전체 연간 조리량 20톤으로 바꿔 주세요.')
    assert 'site_annual_meat_kg' not in changed['fields']
    assert _trace(changed)['duct_reference']['rows'][0]['change']==pytest.approx(117.3)


def test_scope_changes_suspend_proxy_or_require_new_removal_rates():
    state=_run(DUCT_START,DUCT_ACTIVITY,'PM2.5 기준 기존 집진 장치 없음, 새 장치 질량 제거율 75%.')
    alternate=_send(state,'돼지 양념구이로 바꿔주세요.')
    assert _trace(alternate)['duct_reference']['rows'][0]['inlet']==pytest.approx(41.5)
    assert _trace(alternate)['duct_reference']['rows'][0]['change'] is None
    both=_send(state,'PM2.5와 PM10 각각 보여주세요.')
    assert not both['fields'].get('pollutant')
    assert all(row['change'] is None for row in _trace(both)['duct_reference']['rows'])
    for question in ('철판구이로 할게요.', '이제 현장 실측값만 사용해 주세요.'):
        narrower=_send(state,question)
        assert not narrower['result'] and narrower['clarification']
    collision=_send(state,'혼합 메뉴로 돼지 생구이와 오리 생구이입니다.')
    assert collision['result']['seal']==state['result']['seal']
    assert '한 종류' in collision['clarification']['prompt']


def test_relabeling_funding_scope_reopens_budget_and_keeps_subsidy_separate():
    before=_run(BUDGET,SOURCE)
    changed=_send(before,'구비만')
    assert 'budget' not in changed['fields'] and changed['fields']['scope']=='district'
    assert changed['clarification']['field']=='budget'
    assert changed['view_request']=='대화'
    state=_send(changed,'900만원이요.')
    assert state['clarification']['field']=='unit_district'
    state=_send(state,'300만원입니다.')
    cost=_trace(state)['cost']
    assert (cost['covered'],cost['count'],cost['grant'])==(3_000_000,3,18_000_000)
    assert state['history'][0]['result']['seal']==before['result']['seal']
    columns=summary_columns(state['result'],record(state['result']))
    assert all([cell.label for cell in column]==[cell.label for cell in columns[0]] for column in columns)
    assert any(cell.expression=='min(16, ⌊9,000,000 ÷ 3,000,000⌋) = 3 곳' for cell in columns[1])


def test_weekend_activity_uses_only_confirmed_count_and_single_field_followups():
    state=_run(ASK_EFFECT)
    assert state['clarification']['field']=='effect_sites'
    assert _send(state,'17곳입니다.')['clarification']['field']=='effect_sites'
    state=_send(state,'16곳입니다.')
    assert state['clarification']['field']=='pollutant'
    state=_send(state,'PM2.5')
    for answer,field in (('600시간입니다.','base_weekend_hours'),('120시간이요.','weekend_weekday_hours'),
                         ('400시간입니다.','weekend_weekend_hours'),('400시간이요.','weekday_rate')):
        state=_send(state,answer)
        assert state['clarification']['field']==field
    state=_send(state,'평일 발생률 10g/시간, 주말 발생률 18g/시간, 후드 포집률 80%, 덕트 전달률 90%, 기존 집진 장치 없음, 새 장치 질량 제거율 60%.')
    assert state['result']['document']['selection_change']==pytest.approx(21.01248)
    state=_send(state,'주말형 주말 조리시간을 절반으로 줄여줘.')
    assert state['fields']['weekend_weekend_hours']==200
    assert state['result']['document']['selection_change']==pytest.approx(-3.87072)


def test_partial_concentration_keeps_chat_open_and_asks_for_matching_site():
    state=_run(ASK_AIR,'덕트 입구 20mg/m³.')
    assert state['view_request']=='대화'
    assert state['clarification']['field']=='duct_out'
    rejected=_send(state,'5µg/m³입니다.')
    assert rejected['fields']==state['fields'] and rejected['clarification']['field']=='duct_out'
    next_state=_send(rejected,'5mg/m³입니다.')
    assert _trace(next_state)['duct']==75
    next_state=_send(next_state,'보행자 높이 시행 전 농도 30µg/m³.')
    assert next_state['clarification']['field']=='street_after'
    resolved=_send(next_state,'25µg/m³입니다.')
    assert _trace(resolved)['street']==5
    inputs,equations,outputs=record(resolved['result'])
    assert all([cell.label for cell in column]==[cell.label for cell in inputs] for column in (equations,outputs))


def test_study_can_be_selected_when_site_has_no_hourly_factor():
    from clicomap.assistant.cooking_program_question import REFERENCE_PROMPT

    state=_run(BUDGET,SOURCE,ASK_EFFECT,'발생률을 모르는데 참고값을 쓸 수 있나요?')
    assert REFERENCE_PROMPT in state['clarification']['choices'] and state['view_request']=='대화'
    state=_send(state,REFERENCE_PROMPT)
    assert state['fields']['duct_study'] and state['result']['document']['trace']['duct_reference'] is None
    state=_send(state,'숯불 직화, 닭 생구이. 점포당 연간 조리량 1톤입니다.')
    assert _trace(state)['duct_reference']['sites']==5
    assert _trace(state)['duct_reference']['rows'][0]['inlet']==pytest.approx(54.1)


def test_meeting_sheet_prioritizes_source_used_in_its_substitution():
    from clicomap.assistant.meeting_brief_question import selected_record
    from clicomap.planning.cooking_duct_reference import SOURCE
    from clicomap.reporting import process_brief

    prior=_run(DUCT_START,DUCT_ACTIVITY)
    state=_send(prior,'이 계산의 배출량을 회의용 한 장으로 정리해 주세요.')
    revision,result=selected_record(state)
    assert result==prior['result']
    page=process_brief.create(result,revision,record(result))
    assert page['sources'][0]==(SOURCE['title'],SOURCE['url'])
    assert '78.2 kg/년' in process_brief.html(page)

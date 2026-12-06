"""Support-count questions and their next questions retain the user's meaning."""
import pytest
from clicomap.assistant.conversation import new_state,respond,exports
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.capacity_intake import REFERENCE,DESIGN_UNIT,FINANCIAL_ONLY,PUBLIC_EFFECT_COST
from clicomap.assistant.portfolio_parse import CONFIRM
from clicomap.assistant.portfolio_parse import MENU
from fiscal_support import resources

QUESTION='서울 강남구에서 저소득층 보일러 교체에5천만원을 쓰려는데 몇 가구를 지원할 수 있나요?'


@pytest.mark.parametrize('place,code,quantity,announced',[
    ('서울 강남구','11680',60,None),
    ('경기 수원시','41110',128,128),
    ('경기 김포시','41570',128,128),
])
def test_added_2025_notice_sources_distinguish_budget_plan_and_actual(place,code,quantity,announced):
    from clicomap.reporting.calculation_record import build

    r = resources()
    if code == '41570':
        r['regions'].append({'code':code,'name':'경기도 김포시'})
    r['regions'].append({'code':'41115','name':'경기도 수원시팔달구'})
    wording = '2025년 가정용 친환경 보일러 공고 기준으로 몇 대 지원할 수 있나요?'
    state = respond(None, f'{place} {wording}', r, today='2026-11-22')
    result = validate_result(state['result'])
    assert result['kind'] == 'capacity'
    doc = result['document']
    assert doc['request']['region'] == code
    assert doc['local_program_notice'].get('announced_units') == announced
    assert doc['conditional_quantity_upper'] == quantity
    assert not doc['current_remaining_funds_verified']
    assert all(build(result))
    if code == '11680':
        assert '⌊36,000,000 ÷ 600,000⌋' in [row.expression for row in build(result)[1]]
    elif code == '41110':
        assert doc['local_program_notice']['dated_remaining']['units'] == 103
        district = respond(None, f'경기 수원시 팔달구 {wording}', r, today='2026-11-22')
        assert not district['result']
    else:
        from clicomap.assistant.support_capacity import evaluate

        assert doc['reported_support_outcome']['units'] == 94
        assert '94대' in result['summary']
        assert 'gimpocouncil.go.kr' in exports(result)['html']
        adapter = result['adapter_request']
        prior = evaluate(adapter['fields'],r,adapter['question'],adapter['today'],include_support_outcome=False)
        assert 'reported_support_outcome' not in prior['document']
        assert validate_result(prior) == prior
        before_report = evaluate(adapter['fields'],r,adapter['question'],'2025-12-31')
        assert 'reported_support_outcome' not in before_report['document']


def ask(s,text,r):return respond(s,text,r,today='2026-10-29')


def ready(question=QUESTION):
    r=resources();s=ask(new_state(),question,r)
    choice=next(c for c in s['clarification']['choices'] if c in (REFERENCE,DESIGN_UNIT))
    s=ask(s,choice,r);assert s['result'],s['clarification']
    assert s['result']['kind']=='capacity';validate_result(s['result'])
    return s,r


def test_novice_count_does_not_invent_horizon_goal_or_physical_defaults():
    s,r=ready();doc=s['result']['document']
    assert doc['conditional_quantity_upper']==83 and '83가구분' in s['messages'][-1]['content']
    assert not {'years','days','annual_gas_m3','minimum_tonnes','portfolio_goal','daily_km'}&s['fields'].keys()
    assert doc['request']['budget_krw']==50_000_000
    s=ask(s,'예산1억원으로 바꿔줘',r)
    assert s['result']['document']['conditional_quantity_upper']==166


def test_matching_local_notice_caps_design_budget_and_preserves_published_operands():
    from html import escape
    from clicomap.reporting.calculation_record import build

    r=resources()
    r['regions']=[*r['regions'],dict(code='11590',name='서울특별시 동작구')]
    first=respond(None,'서울 동작구 가정용 친환경 보일러 2026년 공고 기준으로 지원금 1억원이면 몇 가구 지원할 수 있어요?',r,today='2026-11-21')
    result=first['result']
    validate_result(result)
    document=result['document']
    assert document['budget_only_quantity_upper']==166 and document['conditional_quantity_upper']==100
    assert document['local_program_notice']['announced_units']==100
    assert document['actual_supported_households'] is None and not document['current_remaining_funds_verified']
    assert 'min(166, 100)' in [row.expression for row in build(result)[1]]
    assert escape(document['local_program_notice']['url']) in exports(result)['html']
    next_turn=respond(first,'예산만 3천만원으로 바꿔줘.',r,today='2026-11-21')
    assert next_turn['result']['document']['conditional_quantity_upper']==50
    assert next_turn['result']['document']['local_program_notice']==document['local_program_notice']


@pytest.mark.parametrize('city,area,code,qty,budget,ledger', [
    ('대전','대전 유성구','30000',1_000,600_000_000,'notice_budget_krw'),
    ('경기 성남','성남시 분당구','41130',69,41_400_000,'notice_budget_krw'),
    ('전북 전주시','전주시 완산구','45110',226,135_600_000,'notice_implied_ceiling'),
])
def test_citywide_boiler_notice_supplies_missing_inputs_without_replacing_a_district(city,area,code,qty,budget,ledger):
    from clicomap.reporting.calculation_record import build

    r=resources()
    r['regions'] += [dict(code=code, name=name) for code,name in (
        ('30200','대전광역시 유성구'),('41135','경기도 성남시분당구'),('41133','경기도 성남시중원구'),
        ('45111','전라북도 전주시완산구'),('45113','전라북도 전주시덕진구'),
    )]
    wording='2025년 가정용 친환경 보일러 공고 기준으로 몇 대 지원할 수 있나요?'
    state=ask(None,f'{city} {wording}',r)
    result=validate_result(state['result'])
    assert result['kind']=='capacity'
    doc=result['document']
    assert doc['request']['region']==code and doc['conditional_quantity_upper']==qty
    assert (doc['fund_ledger'][0]['id'], doc['fund_ledger'][0]['ceiling_krw'])==(ledger,budget)
    assert doc['actual_supported_households'] is None
    assert any(f'{budget:,} ÷ 600,000' in row.expression for row in build(result)[1])
    assert '공고' in exports(result)['html']
    if code=='41130':
        assert any(row['label']=='2024년 지원 실적' and row['value']==69 for row in result['inputs'])
        assert any(row.label=='2024년 공표 지원 실적' for row in build(result)[0])
        assert '2025년 실제 수혜와 현재 잔여 재원은 별도 확인' in result['summary']
    if code=='45110':
        earlier=ask(state,'2024년 공고로 바꿔 주세요.',r)
        assert earlier['result']['document']['conditional_quantity_upper']==460
        assert earlier['result']['document']['fund_ledger'][0]['ceiling_krw']==276_000_000
        assert earlier['history'][-1]['result']['document']['conditional_quantity_upper']==226
    changed=ask(state,'예산만 3천만원으로 바꿔줘.',r)
    assert changed['result']['document']['conditional_quantity_upper']==50
    assert changed['result']['document']['local_program_notice']==doc['local_program_notice']
    households=ask(None,f'{city} 2025년 가정용 친환경 보일러 공고 기준으로 지원 가능 가구 수 계산해줘',r)
    assert households['result']['document']['conditional_quantity_upper']==qty
    outside=ask(None,f'{area} {wording}',r)
    assert outside['result'] is None and '공고가 없습니다' in outside['clarification']['prompt']
    wrong_year=ask(None,f"{city} {wording.replace('2025년','2026년')}",r)
    assert wrong_year['result'] is None and '2026년' in wrong_year['clarification']['prompt']
    assert 'boiler_notice_only' not in {key for row in r['regions'] for key in row}


def test_public_program_uses_declared_year_and_never_projects_other_regions_or_future_notices():
    r=resources()
    r['regions']=[*r['regions'],dict(code='11590',name='서울특별시 동작구'),dict(code='47130',name='경상북도 경주시')]
    question='경주시 가정용 친환경 보일러 공고 기준으로 몇 대 지원할 수 있어요?'
    missing=respond(None,question,r,today='2026-11-21')
    assert missing['pending_recheck']['keys']==['year']
    chosen=respond(missing,'2026년',r,today='2026-11-21')
    doc=chosen['result']['document']
    assert doc['conditional_quantity_upper']==100 and doc['fund_ledger'][0]['id']=='notice_implied_ceiling'
    assert not doc['current_program_verified']
    future=respond(None,question.replace('공고','2026년 공고'),r,today='2026-01-01')
    assert future['result'] is None and '함께 확인한 공고가 없습니다' in future['clarification']['prompt']
    other=respond(None,question.replace('경주시','서울 강남구').replace('공고','2026년 공고'),r,today='2026-11-21')
    assert other['result'] is None and '함께 확인한 공고가 없습니다' in other['clarification']['prompt']


@pytest.mark.parametrize('code,region,place,unit,cap', [
    ('26350','부산광역시 해운대구','부산 해운대구',600_000,545),
    ('28260','인천광역시 서구','인천 서구',600_000,400),
    ('44250','충청남도 계룡시','계룡시',600_000,28),
    ('47130','경상북도 경주시','경주시',600_000,136),
    ('47190','경상북도 구미시','구미시',600_000,131),
    ('11620','서울특별시 관악구','서울 관악구',600_000,220),
    ('42760','강원도 평창군','평창군',600_000,12),
    ('45180','전라북도 정읍시','정읍시',600_000,72),
    ('46880','전라남도 장성군','장성군',600_000,7),
    ('31200','울산광역시 북구','울산 북구',600_000,120),
    ('44270','충청남도 당진시','당진시',600_000,72),
    ('45710','전라북도 완주군','완주군',600_000,20),
    ('26710','부산광역시 기장군','기장군',600_000,303),
])
def test_more_local_boiler_reference_notices(code,region,place,unit,cap):
    r=resources()
    r['regions']=[*[row for row in r['regions'] if row['code']!=code],dict(code=code,name=region)]
    state=ask(None,f'{place} 2025년 가정용 친환경 보일러 공고 기준으로 몇 대 지원할 수 있나요?',r)
    result=state['result']
    assert result is not None,state['clarification']
    validate_result(result)
    doc=result['document']
    assert doc['conditional_quantity_upper']==cap and doc['rate']['value_krw']==unit
    assert doc['actual_supported_households'] is None
    if code=='28260':
        assert doc['local_program_notice']['dated_remaining']=={'as_of':'2025-11-26','units':50}
        assert not doc['current_remaining_funds_verified']
    if code=='45180':
        assert doc['local_program_notice']['dated_remaining']=={'as_of':'2025-11-13','units':8}
        assert not doc['current_remaining_funds_verified']
    if code in ('31200','44270'):
        assert '최대 단가 기준' in result['metrics'][0]['label']
        assert not doc['current_remaining_funds_verified']
    if code in ('45710','26710'):
        assert doc['fund_ledger'][0]['id']=='notice_budget_krw'
        assert doc['fund_ledger'][0]['ceiling_krw']==unit*cap
    if code=='44270':
        from clicomap.dashboard.answer_presentation import calculation_inputs
        from clicomap.reporting.calculation_record import build

        assert doc['fund_ledger'][0]['id']=='notice_budget_krw'
        assert doc['fund_ledger'][0]['ceiling_krw']==43_200_000
        assert ('보일러 공공지원금','대당 최대 600,000원 · 충남 당진시 2025년 공고') in calculation_inputs(result)
        assert any(row.label=='공식 공고 예산' and '43,200,000원' in row.expression for row in build(result)[0])
        changed=ask(state,'예산만 3천만원으로 바꿔줘.',r)
        assert changed['result']['document']['conditional_quantity_upper']==50
        assert len(changed['result']['document']['fund_ledger'])==2


def test_seongdong_general_notice_asks_population_and_uses_its_own_unit_rate():
    r=resources()
    r['regions']=[*r['regions'],dict(code='11200',name='서울특별시 성동구')]
    question='서울 성동구 가정용 친환경 보일러 2026년 공고 기준으로 예산 800만원이면 몇 가구 지원할 수 있나요?'
    pending=ask(None,question,r)
    assert pending['result'] is None
    picked=ask(pending,pending['clarification']['choices'][0],r)
    validate_result(picked['result'])
    document=picked['result']['document']
    assert document['rate']['value_krw']==100_000 and document['conditional_quantity_upper']==80
    assert document['local_program_notice']['announced_units']==160
    unrelated=ask(None,question.replace('보일러 2026년','보일러 취약계층 2026년'),r)
    assert unrelated['result'] is None


@pytest.mark.parametrize('code,region,place,year,announced,affordable,official_budget', [
    ('41570','경기도 김포시','김포시',2025,128,100,None),
    ('41830','경기도 양평군','양평군',2024,31,31,None),
    ('42130','강원도 원주시','원주시',2024,55,55,None),
    ('42130','강원도 원주시','원주시',2025,70,70,42_000_000),
    ('47130','경상북도 경주시','경주시',2024,135,100,None),
    ('41450','경기도 하남시','하남시',2024,69,69,None),
    ('44200','충청남도 아산시','아산시',2025,30,30,None),
    ('28237','인천광역시 부평구','인천 부평구',2025,270,100,None),
])
def test_boiler_public_reference_is_used_only_for_its_program(code,region,place,year,announced,affordable,official_budget):
    r=resources()
    r['regions']=[*[row for row in r['regions'] if row['code']!=code],dict(code=code,name=region)]
    q=f'{place} {year}년 가정용 친환경 보일러 공고 기준으로 예산 6천만원이면 몇 대 지원할 수 있나요?'
    state=ask(None,q,r)
    result=state['result']
    assert result is not None,state['clarification']
    validate_result(result)
    doc=result['document']
    assert doc['local_program_notice']['announced_units']==announced
    assert doc['rate']['value_krw']==600_000
    assert doc['conditional_quantity_upper']==affordable
    assert doc['actual_supported_households'] is None
    if code=='44200':
        assert '해당 모집 물량 30대' in result['summary']
        assert '연간 최종 실적은 별도' in result['summary']
        assert any('4월 모집 공고' in row['basis'] for row in result['inputs'] if row['label']=='공고 보급물량')
    if code=='28237':
        assert next(row for row in result['inputs'] if row['label']=='적용 대당 지원금')['source'] == doc['local_program_notice']['rate_url']
    published=doc['local_program_notice']['published']
    assert respond(None,q,r,today=published[:4]+'-01-01')['result'] is None
    budget_inputs=[row for row in result['inputs'] if row['label']=='공고 사업예산']
    assert [row['value'] for row in budget_inputs]==([] if official_budget is None else [official_budget])
    if official_budget is not None:
        assert budget_inputs[0]['basis']=='공고에 명시한 총사업비'
        assert budget_inputs[0]['source']==doc['local_program_notice']['url']
    assert ask(None,q.replace(str(year),'2023'),r)['result'] is None


@pytest.mark.parametrize('question,upper',[
    ('서울 강남구 보일러 한 대당 지원금을50만원으로 설계하면1억원으로 몇 대 지원할 수 있나요?',200),
    ('서울 강남구 보일러 교체에 총예산5천만원, 보일러 전용2천만원이면 몇 가구까지 지원하죠?',33),
    ('서울 강남구 보일러 신청이40가구인데 예산5천만원으로 몇 집이나 도울 수 있나요?',83),
    ('서울 강남구 보일러 지원 적격 가구는40가구로 확인했어요.5천만원이면 몇 가구를 지원하죠?',40),
    ('서울 강남구 보일러 지원 예산0원이면 몇 가구 가능한가요?',0),
])
def test_native_count_roles(question,upper):
    s,r=ready(question);assert s['result']['document']['conditional_quantity_upper']==upper


def test_plan_is_not_replaced_and_current_program_is_not_verified_by_design_consent():
    s,r=ready('서울 강남구 보일러 지원계획은100가구이고 예산5천만원이에요. 몇 가구 지원이 가능한가요?')
    p=s['result']['document']['requested_plan'];assert p['quantity']==100 and p['required_support_krw']==60_000_000
    assert p['fund_gaps'][0]['gap_krw']==10_000_000
    s,r=ready('서울 강남구에서 지금 신청 가능한 보일러 지원사업으로 몇 가구를 지원할 수 있나요? 예산은5천만원이에요.')
    assert not s['result']['document']['current_program_verified'] and '신규 사업' in s['question']


@pytest.mark.parametrize('question',[
    '서울 강남구 보일러 지원 예산-5천만원이면 몇 가구 가능한가요?',
    '서울 강남구 보일러 지원 예산3천~5천만원이면 몇 가구 가능한가요?',
    '서울 강남구 보일러와 단열을 함께5천만원으로 몇 가구 지원할 수 있나요?',
    '포천시 노후 화물차 저감장치 지원에5천만원이면 몇 대 할 수 있나요?',
    '서울 강남구 구비만5천만원인데 보일러 국비 매칭을 받으면 몇 가구 가능한가요?',
])
def test_invalid_other_technology_or_unresolved_funds_never_become_boiler_count(question):
    r=resources();s=ask(new_state(),question,r);assert not s['result']
    s=ask(s,CONFIRM,r);assert not s['result']


def test_uncertain_unit_reply_updates_unit_not_total_budget():
    r=resources();s=ask(new_state(),'서울 강남구 보일러 대당60만원인데 맞는지는 모르겠어요. 예산5천만원으로 몇 가구 지원하나요?',r)
    assert not s['result'] and s['pending_recheck']['keys']==['unit_support_krw']
    s=ask(s,'50만원',r);assert s['fields']['unit_support_krw']==500000 and s['fields']['budget_million']==50
    s=ask(s,DESIGN_UNIT,r);assert s['result']['document']['conditional_quantity_upper']==100


@pytest.mark.parametrize('outcome',['건강편익은','주민 건강편익도'])
def test_no_health_request_is_not_a_health_optimization(outcome):
    s,r=ready(f'서울 강남구 보일러 지원 가능 가구 수만 보고 싶어요. {outcome} 필요 없고 예산5천만원입니다.')
    assert s['fields'].get('decision_context')!='health' and s['result']['document']['conditional_quantity_upper']==83


def test_effect_followup_uses_declared_scenario_and_checks_a_real_period():
    s,r=ready();s=ask(s,'그83가구를 지원하면 NOx는 얼마나 줄어요?',r)
    assert not s['result'] and s['fields']['quantity_mode']=='effects_requested'
    assert s['fields']['boiler_quantity']==83 and '평가' in s['clarification']['prompt']
    s=ask(s,'6개월 동안',r);s=ask(s,CONFIRM,r)
    assert s['result'],s['clarification']
    assert s['result']['kind']=='calendar' and s['result']['document']['request']['boiler_quantity']==83
    assert s['result']['document']['request']['bus_quantity']==0


def test_ambiguous_previous_quantity_asks_plan_or_budget_bound():
    s,r=ready('서울 강남구 보일러 지원계획은100가구이고 예산5천만원이에요. 몇 가구 지원이 가능한가요?')
    s=ask(s,'그만큼 지원하면 NOx 효과는 얼마나 돼요?',r)
    assert not s['result'] and s['pending_recheck']['origin']=='capacity_effect_quantity'
    assert len(s['clarification']['choices'])==2
    s=ask(s,'83',r);assert s['fields']['boiler_quantity']==83 and s['fields']['execution_mode']=='fixed'


def test_other_objective_is_retained_after_financial_only_view():
    r=resources();s=ask(new_state(),'서울 강남구에서 건강편익을 우선하는 보일러 지원 사업을 검토해줘',r)
    s=ask(s,QUESTION,r);assert s['fields']['decision_context']=='health' and not s['result']
    s=ask(s,FINANCIAL_ONLY,r);s=ask(s,REFERENCE,r)
    assert s['result']['kind']=='capacity' and s['fields']['decision_context']=='health'
    s=ask(s,'그83가구의 NOx 효과를 계산해줘',r)
    assert not s['result'] and s['fields']['decision_context']=='health'


def test_financial_only_followup_retains_explicitly_referenced_municipality():
    from clicomap.assistant.interpretation import create,validate
    r=resources();s=ask(new_state(),'서울 강남구 보일러 교체 사업의 건강영향을 검토해줘',r)
    s=ask(s,'그럼 같은 지역에서 보일러 교체에 예산5천만원이면 몇 가구를 지원하나요?',r)
    assert s['fields']['region']=='11680' and s['fields']['decision_context']=='health'
    s=ask(s,FINANCIAL_ONLY,r);s=ask(s,REFERENCE,r)
    assert s['result']['document']['conditional_quantity_upper']==83
    trace=create(s['result'],s['extraction'])
    assert validate(trace,s['result'])==trace and len(trace['steps'])==3


def test_support_count_with_requested_health_impact_stays_in_health_intake():
    r=resources();s=ask(new_state(),'서울 강남구에서 보일러 예산5천만원으로 몇 가구를 지원하고 주민 건강영향도 볼 수 있을까요?',r)
    assert s['route']=='regional_iam' and not s['result']


def test_user_unit_cost_is_not_silently_used_or_replaced_in_effect_engine():
    s,r=ready('서울 강남구 보일러 대당 지원금을50만원으로 설계하면1억원으로 몇 가구 지원할 수 있나요?')
    s=ask(s,'그200가구를 지원하면 NOx는 얼마나 줄어요?',r)
    assert not s['result'] and PUBLIC_EFFECT_COST in s['clarification']['choices']
    s=ask(s,PUBLIC_EFFECT_COST,r)
    assert 'unit_support_krw' not in s['fields'] and s['fields']['boiler_quantity']==200


@pytest.mark.parametrize('question',[
    '서울 강남구에서 예산1억원으로 버스 장치와 보일러를 몇 대씩 지원할 수 있나요?',
    '서울 강남구에서 보일러는 제외하고 버스 장치에 예산1억원이면 몇 대 지원할 수 있나요?',
    '서울 강남구에서 가구당 보일러2대에 지원금5천만원이면 몇 가구 지원할 수 있나요?',
])
def test_other_policy_counts_and_multiple_units_per_household_need_their_own_scope(question):
    r=resources();s=ask(new_state(),question,r)
    assert not s['result'];s=ask(s,REFERENCE,r);assert not s['result']


def test_generic_supported_menu_does_not_choose_boiler_count_for_a_truck_question():
    r=resources();s=ask(new_state(),'포천시 화물차 저감장치에 예산5천만원이면 몇 대 지원할 수 있나요?',r)
    assert not s['result'];s=ask(s,MENU,r)
    assert not s['result'] and '물량' in s['clarification']['prompt']


@pytest.mark.parametrize('unit',['2','10','두'])
def test_multiple_boilers_per_household_are_not_reported_as_the_same_household_count(unit):
    r=resources();s=ask(new_state(),'서울 강남구에서 가구당 보일러'+unit+'대에 예산5천만원이면 몇 가구 지원할 수 있나요?',r)
    assert not s['result'];s=ask(s,REFERENCE,r)
    assert not s['result'] and '가구' in s['clarification']['prompt']


def test_percentage_reply_is_not_a_declared_installation_count():
    s,r=ready('서울 강남구 보일러 지원계획100가구이고 예산5천만원으로 몇 가구 가능한가요?')
    s=ask(s,'그만큼 지원하면 NOx는 얼마나 줄어요?',r)
    s=ask(s,'40%',r)
    assert not s['result'] and s['fields'].get('boiler_quantity') is None
    assert '비율' in s['clarification']['prompt']
    s=ask(s,'40',r)
    assert s['fields']['boiler_quantity']==40 and s['fields']['execution_mode']=='fixed'


def test_followup_application_plan_eligibility_and_unit_price_need_not_repeat_the_whole_question():
    s,r=ready();s=ask(s,'신청40가구이고 지원 계획은100가구예요',r)
    assert s['result'],s['clarification']
    d=s['result']['document'];assert d['request']['applicant_quantity']==40 and d['requested_plan']['quantity']==100
    assert d['conditional_quantity_upper']==83 and d['requested_plan']['fund_gaps'][0]['gap_krw']==10_000_000
    s=ask(s,'적격 상한은40가구입니다',r)
    assert s['result']['document']['conditional_quantity_upper']==40
    s=ask(s,'대당 지원금50만원으로 바꿔줘',r)
    assert s['result'],s['clarification']
    assert s['result']['document']['rate']['value_krw']==500000
    assert s['result']['document']['request']['budget_krw']==50_000_000


@pytest.mark.parametrize('text,key,reply',[
    ('대당60만원과 대당50만원 중 어느 것으로 바꿀지 모르겠어요','unit_support_krw','50만원'),
    ('지원 계획은100가구에서200가구로 바꿀게요','boiler_quantity','200'),
    ('신청40가구에서30가구로 변경됐어요','boiler_applicants','30'),
    ('적격 상한을 바꿔줘','boiler_capacity','40'),
])
def test_contextual_ambiguous_or_missing_replacement_keeps_a_typed_pending_question(text,key,reply):
    s,r=ready();s=ask(s,text,r)
    assert not s['result'] and s['pending_recheck']['keys']==[key]
    s=ask(s,REFERENCE,r);assert not s['result']
    s=ask(s,reply,r);assert s['fields'][key]==(500000 if key=='unit_support_krw' else int(reply))
    if not s['result']:s=ask(s,DESIGN_UNIT,r)
    assert s['result'],s['clarification']


def test_current_program_question_does_not_reuse_previous_design_permission():
    s,r=ready();s=ask(s,'현재 공고에 남아 있는 실제 지원 물량을 알려줘',r)
    assert not s['result'] and s['fields']['quantity_basis']=='current_program_requested'
    assert REFERENCE in s['clarification']['choices']
    s=ask(s,REFERENCE,r)
    assert s['result'] and not s['result']['document']['current_program_verified']

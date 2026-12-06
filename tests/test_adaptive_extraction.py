"""Real analyst phrasing, physical units, purpose changes and proposal lineage."""
import json
import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation_parse import local,llm_patch,RATE_FIELDS,validate
from clicomap.assistant.extraction_grounding import capture_audit,find_money,number_value


def test_novice_future_budget_and_ambiguous_city_stay_grounded(monkeypatch):
    regions=[
        {'code':'11545','name':'서울특별시 금천구'}, {'code':'41610','name':'경기도 광주시'},
        {'code':'29110','name':'광주광역시 동구'},
    ]
    budget='서울 금천구에서 내년 대기질 사업비가 7억 원이에요.'
    ambiguous='광주에서 공장 미세먼지를 줄이는 사업을 보고 싶어요.'
    monkeypatch.setattr(provider,'request_json',lambda *args,**kwargs: {
        'route':None,'updates':[{'key':'budget_million','value':700,'quote':'내년 대기질 사업비가 7억 원이에요.'}]})
    assert llm_patch(budget,{},regions,object())[1]['budget_million']==700
    monkeypatch.setattr(provider,'request_json',lambda *args,**kwargs: {
        'route':None,'updates':[{'key':'region','value':'29110','quote':'광주'}]})
    assert llm_patch(ambiguous,{},regions,object())[1]=={}
    _, fields, issues=local(ambiguous,regions)
    assert 'region' not in fields and '광주광역시와 경기도 광주시' in issues[0]
    assert local('경기도 광주에서 검토',regions)[1]['region']=='41610'
    assert local('광주 동구에서 검토',regions)[1]['region']=='29110'

REGIONS=[dict(code='11680',name='서울특별시 강남구'),dict(code='31140',name='울산광역시 남구'),dict(code='26170',name='부산광역시 남구')]


def test_per_day_cost_does_not_supply_a_duration():
    text = '울산 남구에서 두 조치를 각각 하루 1,500만원, 2,000만원으로 시행하면 예산 1억에서 며칠 할 수 있어요?'
    _, fields, _ = local(text, REGIONS)
    assert 'days' not in fields and fields['budget_million'] == 100
    from clicomap.assistant.extraction_grounding import grounded_numeric
    assert grounded_numeric('budget_million', 100, '예산 1억', text)
    _, fields, issues = local('울산 남구에서 이틀 시행하고, 운영비는 하루 2천만원으로 봅니다.', REGIONS)
    assert fields['days'] == 2 and not issues


@pytest.mark.parametrize('phrase,value',[
    ('예산1억5천만원',150.),('예산은 딱5천만원을 넘지 않게',50.),('예산오천만원',50.),
    ('예산일억오천만원',150.),('예산1.5억원',150.),('예산2천5백만원',25.),('예산100만원',1.),
    ('우리가 쓸 수 있는 돈은 오천만원',50.)])
def test_korean_compound_budget_not_truncated(phrase,value):
    assert find_money(phrase,'예산')==value
    assert local(phrase,REGIONS)[1]['budget_million']==value


@pytest.mark.parametrize('expression',['예산 마이너스 1억원','예산은 -1억원','예산 −5000만원','마이너스 1억원 예산'])
def test_negative_budget_requires_confirmation_without_calling_ai(monkeypatch,expression):
    from clicomap.assistant.conversation import new_state,respond
    from portfolio_support import resources
    monkeypatch.setattr(provider,'request_json',lambda *a,**k:pytest.fail('invalid budget must not call AI'))
    text='서울 강남구 1년 '+expression+'으로 NOx를 줄이는 정책을 추천해줘'
    s=respond(new_state(),text,resources(),use_llm=True,config=object(),today='2026-10-29')
    assert s['result'] is None and '음수' in s['clarification']['prompt']
    assert s.get('pending_recheck',{}).get('keys')==['budget_million']
    assert 'budget_million' not in s['fields']


def test_revised_budget_is_not_mistaken_for_a_negative_budget():
    _,fields,issues=local('서울 강남구 예산 1억원에서 5천만원으로 줄여줘',REGIONS)
    assert not any('음수' in str(issue) for issue in issues)
    assert fields['budget_million']==50


@pytest.mark.parametrize('phrase,value',[
    ('예산 1억 5천만원',150.),('예산 일억 오천만원',150.),('예산1억 5천 2백만원',152.),
    ('예산1억원 말고5천만원으로',50.),('예산1억 대신 예산5천만원으로',50.),
    ('예산 1억원에서 5천만원으로 줄여',50.)])
def test_spaced_and_revised_money_is_one_current_budget(monkeypatch,phrase,value):
    assert local(phrase,REGIONS)[1]['budget_million']==value
    stub(monkeypatch,[dict(key='budget_million',value=value,quote=phrase)])
    assert llm_patch(phrase,{},REGIONS,object())[1]['budget_million']==value
    if '말고' in phrase or '대신' in phrase:
        stub(monkeypatch,[dict(key='budget_million',value=100,quote=phrase)])
        assert 'budget_million' not in llm_patch(phrase,{},REGIONS,object())[1]


def test_corrected_minimum_uses_latest_mass_and_ai_cannot_restore_negated_target(monkeypatch):
    text='NOx 최소100kg 말고2000kg을 달성하는 최소비용'
    _,fields,issues=local(text,REGIONS,portfolio_context=True)
    assert not issues and fields['nox_minimum_tonnes']==2. and fields['objective']=='min_cost'
    stub(monkeypatch,[dict(key='nox_minimum_tonnes',value=2,quote=text)])
    assert llm_patch(text,{},REGIONS,object())[1]['nox_minimum_tonnes']==2
    stub(monkeypatch,[dict(key='nox_minimum_tonnes',value=.1,quote=text)])
    with pytest.raises(ValueError):llm_patch(text,{},REGIONS,object())
    assert local('NOx 최소100kg 말고',REGIONS,portfolio_context=True)[2]


@pytest.mark.parametrize('text',[
    'NOx를 가장 많이 줄이는 것이 중요하고 CO 효과도 함께 알려줘',
    'NOx 우선으로 가장 많이 줄이고 직접PM2.5감축량도 보여줘'])
def test_primary_goal_is_not_replaced_by_secondary_display_species(monkeypatch,text):
    _,f,issues=local(text,REGIONS,portfolio_context=True)
    assert not issues and f['portfolio_goal']=='NOx' and f['objective']=='max_reduction'
    secondary='CO' if ' CO ' in text else 'PM2.5'
    stub(monkeypatch,[dict(key='portfolio_goal',value=secondary,quote=text)])
    with pytest.raises(ValueError):llm_patch(text,{},REGIONS,object())


@pytest.mark.parametrize('additive',['만 말고','뿐만 아니라','에 더해'])
def test_additive_emissions_request_does_not_use_a_single_ai_ranking(additive,monkeypatch):
    from clicomap.assistant.extraction_grounding import display_species

    text = f'배달 오토바이 300대 전환 지원을 하면 PM2.5{additive} 질소산화물도 얼마나 줄어요?'
    assert display_species(text)==['PM2.5','NOx']
    stub(monkeypatch,[dict(key='portfolio_goal',value='PM2.5',quote=text)])
    _,updates=llm_patch(text,{},REGIONS,object())
    assert 'portfolio_goal' not in updates
    assert display_species('PM2.5를 빼고 질소산화물만 계산해 주세요.')==[]


def test_policy_both_does_not_create_pollutant_tradeoff():
    _,f,issues=local('조합 허용, 버스와 보일러 둘 다 함께 설치해도 좋아',REGIONS,portfolio_context=True)
    assert not issues and f['mix_mode']=='allow' and 'portfolio_goal' not in f


@pytest.mark.parametrize('text,scope',[
    ('전체 사업비 예산1억원','total_project_cost'),('초기비와 운영비 모두 포함한 예산1억원','total_project_cost'),
    ('국비와 시비 합산 공공지원금 총액1억원','public_support_reserve'),('시비만 예산1억원','local_only')])
def test_financial_boundary_is_explicit_not_assumed_public_grant(text,scope):
    route,f,_=local(text,REGIONS)
    assert route=='portfolio' and f['budget_scope']==scope
    validate(f,REGIONS)


@pytest.mark.parametrize('text,action',[
    ('제한 풀고 버스도 포함해서 비교해줘','include_bus'),('보일러도 다시 포함해줘','include_boiler'),
    ('조합 제한을 풀고 비교해줘','allow_mix')])
def test_clear_constraint_relaxation_has_no_invented_execution_count(monkeypatch,text,action):
    _,f,_=local(text,REGIONS,portfolio_context=True)
    assert f['constraint_action']==action and not {'bus_quantity','boiler_quantity','bus_capacity','boiler_capacity'}&f.keys()
    stub(monkeypatch,[dict(key='constraint_action',value=action,quote=text)])
    assert llm_patch(text,{},REGIONS,object())[1]['constraint_action']==action
    assert 'constraint_action' not in local('사업장 가동제한을 풀면 어떻게 돼?',REGIONS,portfolio_context=True)[1]


@pytest.mark.parametrize('text,purpose',[
    ('감축량만 정확히 보여줘','effects'),('이전 관측을 보여줘','evidence'),('왜 이 정책이 더 나아?','comparison')])
def test_display_purpose_reaches_legacy_comparison_without_installation_fields(text,purpose):
    route,f,_=local(text,REGIONS,previous_route='comparison')
    assert route in ('comparison','specialist') and f['view_purpose']==purpose
    assert not {'execution_mode','portfolio_goal','bus_quantity','boiler_quantity','capacity_mode'}&f.keys()


def test_daily_activity_does_not_replace_three_year_investment_with_one_day():
    _,f,issues=local('서울 강남구에서 예산1억원 3년 정책조합 NOx우선, 버스3대. 하루에80km씩 속도30km/h 연간가스800m3 기존효율75%',REGIONS,today='2026-10-28')
    assert not issues and f['years']==3 and 'days' not in f
    assert (f['daily_km'],f['speed_kmh'],f['annual_gas_m3'],f['reference_efficiency'])==(80.,30.,800.,.75)
    assert not RATE_FIELDS&f.keys() and 'reduction_pct' not in f


def test_exact_effect_count_is_distinct_from_available_capacity():
    route,f,issues=local('서울 강남구에서 3년 버스는 정확히10대에 장치를 설치하면 NOx를 얼마나 줄여?',REGIONS)
    assert route=='portfolio' and not issues and f['execution_mode']=='fixed'
    assert f['bus_quantity']==10 and 'bus_capacity' not in f and f['view_purpose']=='effects'
    _,upper,_=local('서울 강남구에서 예산1억원으로3년 어떤 정책을 추천해? 버스최대10대까지 가능',REGIONS)
    assert upper['bus_capacity']==10 and 'bus_quantity' not in upper and upper['execution_mode']=='optimize'
    _,fixed,_=local('버스3대로 고정해줘',REGIONS,portfolio_context=True)
    assert fixed['bus_quantity']==3 and fixed['execution_mode']=='fixed'


@pytest.mark.parametrize('q,expected',[('PM2.5 말고 NOx 우선','NOx'),('NOx가 아니라 NH3 우선','NH3'),('SOx보다 CO를 우선','CO'),('NOx 말고 총부유먼지 우선','TSP')])
def test_negative_goal_mentions_are_not_selected(q,expected):
    route,f,issues=local(q,REGIONS,portfolio_context=True)
    assert route=='portfolio' and not issues and f['portfolio_goal']==expected
    validate(f,REGIONS)


def test_exclusion_and_single_policy_phrasing_stays_in_portfolio():
    route,f,_=local('버스는 빼고 보일러60대만 검토해줘',REGIONS,portfolio_context=True)
    assert route=='portfolio' and f['bus_capacity']==0 and f['boiler_capacity']==60
    route,f,_=local('보일러는 제외하고 조합은 하지 말고 한 정책으로만',REGIONS,portfolio_context=True)
    assert route=='portfolio' and f['boiler_capacity']==0 and f['mix_mode']=='single'


def test_minimum_cost_target_units_and_non_default_tradeoff_pair():
    _,f,issues=local('서울 강남구 예산1억원 3년 정책조합 NOx를 최소100kg 달성하는 최소비용. 최대 감축 말고',REGIONS)
    assert not issues and f['objective']=='min_cost' and f['nox_minimum_tonnes']==.1
    assert f['portfolio_goal']=='NOx' and f['view_purpose']=='target'
    assert local('NOx와 CO 둘 다 대표 대안 비교',REGIONS,portfolio_context=True)[2]


def test_evidence_and_confidence_followup_does_not_become_reduction_rate():
    route,f,issues=local('NOx95% 신뢰구간과 실제 관측 검증 근거를 알려줘',REGIONS,portfolio_context=True)
    assert route=='portfolio' and not issues and f['view_purpose']=='evidence'
    assert not RATE_FIELDS&f.keys() and 'reduction_pct' not in f
    from clicomap.assistant.portfolio_parse import CONFIRM
    _,consent,_=local(CONFIRM,REGIONS,portfolio_context=True)
    assert consent['portfolio_basis']=='references_confirmed' and 'view_purpose' not in consent
    _,evidence,_=local('PM2.5계수의 대표성과 근거를 설명해줘',REGIONS,portfolio_context=True)
    assert evidence['view_purpose']=='evidence' and 'portfolio_goal' not in evidence


def test_yearly_calendar_and_supported_month_period_are_explicit():
    _,f,issues=local('서울 강남구 3년 정책조합 평가기간2026-11-01부터2029-10-31까지',REGIONS,today='2026-10-28')
    assert not issues and f['years']==3 and f['start']=='2026-11-01' and 'days' not in f
    _,months,issues=local('기간을6개월로 바꿔줘',REGIONS,portfolio_context=True)
    assert not issues and months['period_months']==6 and months['calendar_mode']=='execution_v1'
    assert 'years' not in months and 'days' not in months
    _,f,_=local('서울 강남구 내년부터3년 정책조합',REGIONS,today='2026-10-28')
    assert f['start']=='2027-01-01'


def stub(monkeypatch,updates):
    monkeypatch.setattr(provider,'request_json',lambda *a,**k:dict(route='portfolio',updates=updates))


@pytest.mark.parametrize('value',['서울 강남구','서울특별시 강남구','11680'])
def test_ai_region_names_are_resolved_against_grounded_quote(monkeypatch,value):
    text='서울 강남구 1년 예산 5천만원으로 NOx를 최대한 줄여줘'
    stub(monkeypatch,[dict(key='region',value=value,quote='서울 강남구')])
    with capture_audit() as trace:_,fields=llm_patch(text,{},REGIONS,object())
    assert fields['region']=='11680' and trace[-1]['status']=='accepted'


@pytest.mark.parametrize('value,quote,text,ambiguous',[
    ('부산 남구','울산 남구','울산 남구의 정책',False),
    ('남구','남구','남구의 정책',True),
    ('서울 강남구','서울특별시 강남구','서울특별시 강남구와 부산광역시 남구 비교',True),
])
def test_ai_region_names_do_not_bypass_ambiguous_or_conflicting_grounding(monkeypatch,value,quote,text,ambiguous):
    stub(monkeypatch,[dict(key='region',value=value,quote=quote)])
    if ambiguous:
        with capture_audit() as trace:
            assert 'region' not in llm_patch(text,{},REGIONS,object())[1]
        assert 'region' in getattr(local(text,REGIONS)[2][0],'input_keys',())
        assert any(event['key']=='region' and event['status']=='ignored' for event in trace)
    else:
        with pytest.raises(ValueError):llm_patch(text,{},REGIONS,object())


def test_grounded_ai_physical_data_enters_fields_with_audit(monkeypatch):
    text='버스가 하루에80km씩 운행한다는 걸 적용해줘'
    stub(monkeypatch,[dict(key='daily_km',value=80,quote='하루에80km씩')])
    with capture_audit() as trace:route,f=llm_patch(text,{},REGIONS,object())
    assert route=='portfolio' and f['daily_km']==80
    assert trace==[dict(key='daily_km',value=80,quote='하루에80km씩',status='accepted',reason='원문·단위·지원 범위를 확인함')]


def test_echoed_context_and_empty_suggestion_do_not_discard_valid_update(monkeypatch):
    text='예산을 5천만원으로 바꿔줘'
    context=dict(region='11680',portfolio_goal='NOx')
    stub(monkeypatch,[dict(key='region',value='서울 강남구',quote='서울 강남구'),
        dict(key='portfolio_goal',value='NOx',quote='NOx'),dict(key='days',value=None,quote=''),
        dict(key='budget_million',value=50,quote='예산을 5천만원')])
    with capture_audit() as trace:route,fields=llm_patch(text,context,REGIONS,object())
    assert route=='portfolio' and fields=={'budget_million':50}
    assert [p['status'] for p in trace]==['ignored','ignored','ignored','accepted']
    stub(monkeypatch,[dict(key='portfolio_goal',value='NOx',quote='NOx')])
    assert llm_patch('그 조건을 유지해줘',context,REGIONS,object())==(None,{})


def test_incomplete_ai_quote_cannot_cancel_a_goal_explicit_in_the_complete_question(monkeypatch):
    text='서울 강남구에서 예산1억원으로 3년 NOx를 가장 많이 줄이는 정책을 추천해줘.'
    stub(monkeypatch,[dict(key='objective',value='max_reduction',quote='줄이는 정책을 추천해줘'),
        dict(key='region',value='서울 강남구',quote='서울 강남구')])
    with capture_audit() as trace:_,fields=llm_patch(text,{},REGIONS,object())
    assert fields=={'region':'11680'}
    assert local(text,REGIONS)[1]['objective']=='max_reduction'
    assert [p['status'] for p in trace]==['ignored','accepted']


def test_ai_wrong_budget_is_rejected_while_confirmed_local_budget_and_other_ai_fields_survive(monkeypatch):
    from clicomap.assistant.conversation import new_state,respond
    from portfolio_support import resources
    text='서울 강남구 1년 예산 5천만원으로 NOx를 최대한 줄여줘'
    stub(monkeypatch,[dict(key='region',value='서울 강남구',quote='서울 강남구'),
        dict(key='years',value=1,quote='1년'),dict(key='budget_million',value=5,quote='5천만원'),
        dict(key='portfolio_goal',value='NOx',quote='NOx')])
    s=respond(new_state(),text,resources(),use_llm=True,config=object(),today='2026-10-29')
    assert s['fields']['region']=='11680' and s['fields']['budget_million']==50
    assert s['extraction']['interpreter']=='compatible_llm'
    assert any(p['key']=='budget_million' and p['status']=='rejected' for p in s['extraction']['proposals'])
    assert s['clarification'] and not s['result']


def test_future_project_funds_ground_a_budget_but_historical_cost_does_not():
    from clicomap.assistant.extraction_grounding import grounded_numeric

    text = '서울 강남구에서 내년 대기질 사업비는 7억 원입니다. 어떤 정책을 비교할까요?'
    assert local(text, REGIONS)[1]['budget_million'] == 700
    assert grounded_numeric('budget_million', 700, '내년 대기질 사업비는 7억 원', text)
    historical = '올해 대기질 사업비 7억원 중 실제 집행액을 보여줘.'
    assert 'budget_million' not in local(historical, REGIONS)[1]
    assert not grounded_numeric('budget_million', 700, '사업비 7억원', historical)


def test_optional_optimization_is_not_inferred_from_one_payer_cost(monkeypatch):
    text = '서울 강남구 세탁소 VOC 사업의 자부담을 낮추고, 사용한 공개자료를 보여줘요.'
    monkeypatch.setattr(provider, 'request_json', lambda *a, **k: {
        'route': 'voc',
        'updates': [dict(key='objective', value='min_cost', quote='자부담을 낮추고'),
                    dict(key='region', value='11680', quote='서울 강남구')],
    })
    with capture_audit() as trace:
        _, fields = llm_patch(text, {}, REGIONS, object())
    assert fields == {'region': '11680'} and trace[0]['status'] == 'ignored'


def test_attendance_frequency_is_not_a_vehicle_schedule(monkeypatch):
    from clicomap.assistant.conversation import respond

    resources = {'regions': REGIONS}
    start = '울산 남구 부두 전력과 어린이집 공기 정화를 같은 비용 대비 건강효과로 평가할 수 있나요?'
    state = respond(None, start, resources, today='2026-12-03')
    assert state['fields']['decision_context'] == 'health'
    wording = '어린이집이 12곳이고 아동이 모두 매일 등원하지는 않아요.'
    monkeypatch.setattr(provider, 'request_json', lambda *a, **k: {
        'route': 'comparison',
        'updates': [dict(key='traffic_week', value='all', quote='매일')],
    })
    after = respond(state, wording, resources, today='2026-12-03', use_llm=True, config=object())
    assert after['fields']['decision_context'] == 'health'
    assert 'traffic_week' not in after['fields'] and after['result'] is None


@pytest.mark.parametrize('text,key,value,quote',[
    ('예산은 오천만원','budget_million',80,'오천만원'),
    ('NOx를 최소100kg 줄여','nox_minimum_tonnes',3,'NOx를 최소100kg'),
    ('목표는 바꾸지 말고 예산5천만원','portfolio_goal','PM2.5','목표는 바꾸지 말고'),
    ('버스3대만','bus_capacity',99,'버스3대'),
    ('NOx 최소100kg','pm25_minimum_tonnes',.1,'NOx 최소100kg')])
def test_ai_quoted_span_must_support_value_units_and_goal(monkeypatch,text,key,value,quote):
    stub(monkeypatch,[dict(key=key,value=value,quote=quote)])
    with capture_audit() as trace:
        if key=='budget_million':assert key not in llm_patch(text,{},REGIONS,object())[1]
        else:
            with pytest.raises(ValueError):llm_patch(text,{},REGIONS,object())
    assert trace[-1]['status']=='rejected'


@pytest.mark.parametrize('text,key,value,quote',[
    ('설치비5천만원이고 예산은 아직 몰라','budget_million',50,'설치비5천만원'),
    ('지난해 NOx100kg을 배출했어','nox_minimum_tonnes',.1,'NOx100kg을 배출했어'),
    ('현재NOx100kg이고 최소비용 대안은?','nox_minimum_tonnes',.1,'현재NOx100kg이고 최소비용')])
def test_number_agreement_alone_does_not_change_cost_or_effect_role(monkeypatch,text,key,value,quote):
    stub(monkeypatch,[dict(key=key,value=value,quote=quote)])
    with pytest.raises(ValueError):llm_patch(text,{},REGIONS,object())


def test_ai_can_normalize_kg_and_korean_currency_without_inventing(monkeypatch):
    text='예산오천만원으로 NOx를 최소100kg 줄여'
    stub(monkeypatch,[dict(key='budget_million',value=50,quote='오천만원'),dict(key='nox_minimum_tonnes',value=.1,quote='NOx를 최소100kg')])
    with capture_audit() as trace:_,f=llm_patch(text,{},REGIONS,object())
    assert f==dict(budget_million=50,nox_minimum_tonnes=.1) and all(t['status']=='accepted' for t in trace)
    stub(monkeypatch,[dict(key='budget_million',value=100,quote='예산1억')])
    assert llm_patch('예산1억',{},REGIONS,object())[1]==dict(budget_million=100)


def test_hallucinated_physical_defaults_and_proxy_consent_stay_ignored(monkeypatch):
    text='정책 비교'
    stub(monkeypatch,[dict(key='bus_capacity',value=99,quote=text),dict(key='daily_km',value=99,quote=text),dict(key='portfolio_basis',value='references_confirmed',quote=text)])
    with capture_audit() as trace:_,f=llm_patch(text,{},REGIONS,object())
    assert f=={} and all(t['status']=='ignored' for t in trace)


def test_audit_is_isolated_and_does_not_echo_unknown_secret_fields(monkeypatch):
    secret='sk-synthetic-secret-not-a-real-key'
    stub(monkeypatch,[dict(key='api_key',value=secret,quote='정책')])
    with capture_audit() as outer:
        with capture_audit() as inner:
            with pytest.raises(ValueError):llm_patch('정책',{},REGIONS,object())
        assert outer==[] and inner[0]['key']=='unsupported'
    assert secret not in json.dumps(inner)

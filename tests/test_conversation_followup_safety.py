"""User journeys: preserve constraints and independently check physical arithmetic."""
from copy import deepcopy
from datetime import date,timedelta
import json
import pandas as pd
import pytest

from clicomap.assistant.conversation import new_state,respond,exports
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.conversation_parse import local,llm_patch
from clicomap.assistant.traffic_intake import CONFIRM
from clicomap.scenarios.emission_inventory import SPECIES
from clicomap.scenarios.regional import POLICY_SECTORS
from portfolio_support import resources as portfolio_resources


def resources():
    r=portfolio_resources()
    r['regions']+=[dict(code='11305',name='서울특별시 강북구')]
    r['versions']={'test':'synthetic'}
    sectors=sorted(set(POLICY_SECTORS['vehicle_restriction'])|set(POLICY_SECTORS['industrial_control']))
    r['capss']=pd.DataFrame([dict(sgg_code=region['code'],year=2023,sector=s,
        **{key:365. for key in SPECIES.values()}) for region in r['regions'] for s in sectors])
    return r


def ask(state,text,r,**kw):return respond(state,text,r,today='2026-11-05',**kw)


def test_original_scope_and_period_survive_location_clarification():
    r=resources()
    s=ask(new_state(),'서울 전체에서 차량 2부제를 평일에만 한 달 동안 시행하면 효과는?',r)
    assert s['fields']['traffic_months']==1 and s['fields']['traffic_week']=='weekdays'
    s=ask(s,'강남구',r)
    assert s['fields']['policy']=='vehicle_restriction' and s['fields']['group']=='short'
    assert '시작할 날짜' in s['clarification']['prompt']
    s=ask(s,'2026년11월9일',r)
    assert CONFIRM in s['clarification']['choices']
    s=ask(s,CONFIRM,r)
    assert s['result'],s['clarification']
    d=s['result']['document'];row=d['request']['candidates'][1]
    assert d['request']['days']==30 and row['active_days']==22
    assert row['active_dates'][0]=='2026-11-09' and row['active_dates'][-1]=='2026-12-08'
    assert d['candidates'][1]['gross_cost_million'] is None
    assert len(d['candidates'])==2 and d['candidates'][1]['policy']=='vehicle_restriction'
    assert '실제 정책 효과' in s['result']['summary']
    assert validate_result(json.loads(json.dumps(s['result'])))==s['result']
    assert exports(s['result'])['json']
    from clicomap.reporting.adaptive_results import build
    from clicomap.reporting.municipal_brief import create
    from clicomap.planning.municipal_context import unavailable
    board=build(create(s['result'],unavailable('11680','Synthetic observations unavailable')))
    assert any('22일 시행' in str(tile) for tile in board['tiles'])
    assert next(x for x in board['allocation_rows'] if x['focused'])['status']=='effect_only'


@pytest.mark.parametrize('start',['2026-11-09','2026-11-07','2027-01-01','2028-02-27','2027-12-29'])
@pytest.mark.parametrize('week',['평일에만','매일'])
@pytest.mark.parametrize('days',[7,14])
def test_dates_cost_and_nine_species_match_independent_calendar(start,week,days):
    r=resources()
    s=ask(new_state(),f'서울 강남구에서 {start}부터 {days}일 동안 차량 이부제를 {week} 시행. 대상 비중80%, 면제율10%, 준수율75%, 순주행 감소율60%. 초기비100백만원 운영비2백만원 절감액0',r)
    assert s['result'],s['clarification']
    d=s['result']['document'];row=d['candidates'][1];request=d['request']['candidates'][1]
    dates=[date.fromisoformat(start)+timedelta(days=i) for i in range(days)]
    dates=[x for x in dates if week=='매일' or x.weekday()<5]
    fraction=sum(1/(366 if x.year%4==0 else 365) for x in dates)
    stock=365*len(POLICY_SECTORS['vehicle_restriction'])
    expected=stock*fraction*.5*.8*.9*.75*.6
    assert request['active_dates']==[x.isoformat() for x in dates]
    assert all(x==pytest.approx(expected) for x in row['reductions'].values())
    assert row['gross_cost_million']==100+2*len(dates)
    assert validate_result(s['result'])==s['result']


def test_period_and_compliance_followups_change_only_intended_factors():
    r=resources();s=ask(new_state(),'서울 강남구에서 2026-11-09부터 평일에만 한 달 동안 차량 2부제',r)
    s=ask(s,CONFIRM,r);before=deepcopy(s)
    s=ask(s,'일주일 동안, 단 평일에만',r)
    assert s['fields']['days']==7 and 'traffic_months' not in s['fields']
    assert s['result']['document']['request']['candidates'][1]['active_days']==5
    first=s['result']['document']['candidates'][1]['reductions']['NOx']
    s=ask(s,'준수율50%',r)
    assert s['result']['document']['candidates'][1]['reductions']['NOx']==pytest.approx(first/2)
    assert s['fields']['region']==before['fields']['region'] and s['fields']['start']==before['fields']['start']
    s=ask(s,'한 달 동안',r)
    assert 'days' not in s['fields'] and s['fields']['traffic_months']==1


def test_first_period_confirmation_does_not_erase_compatible_policy():
    r=resources();s=ask(new_state(),'서울 강남구 차량 운행제한 효과를 알려줘',r)
    s=ask(s,'단기 실행으로 검토',r)
    assert s['fields']['policy']=='vehicle_restriction'


def test_capacity_replies_do_not_select_single_policy_or_fixed_execution():
    r=resources();s=ask(new_state(),'서울 강남구에서 내년부터3년 공공지원금5억원으로 NOx를 최대한 줄이려면? 한 사업과 나눠 하는 안 비교',r)
    s=ask(s,'현장 물량을 입력할게요',r)
    s=ask(s,'버스 100대',r)
    assert not s['fields'].get('execution_focus') and 'bus_quantity' not in s['fields']
    s=ask(s,'버스 100대 보일러 1000대',r)
    s=ask(s,'공개 근거·대용값으로 예비 비교',r)
    assert s['result'],s['clarification']
    d=s['result']['document']
    assert d['request']['bus_capacity']==100 and d['request']['boiler_capacity']==1000
    assert s['fields'].get('execution_focus') not in ('vehicle','boiler')
    assert 'bus_quantity' not in s['fields'] and 'boiler_quantity' not in s['fields']


def test_broad_budget_request_and_priority_change_preserve_horizon_place_budget():
    r=resources();s=ask(new_state(),'서울시 강북구에서 예산10억으로 장기 저감을 시행하려고 하는데 어떤 사업 하면 좋을까?',r)
    assert s['route']=='portfolio'
    s=ask(s,'향후 5년',r)
    assert s['fields']['years']==5 and '3년' in s['clarification']['prompt']
    s=ask(s,'NOx 말고 전체 PM2.5 저감에 초점을 맞춰줘',r)
    assert s['fields']['region']=='11305' and s['fields']['budget_million']==1000 and s['fields']['years']==5
    assert s['fields']['portfolio_goal']=='PM2.5' and not s['result']
    s=ask(s,'3년 투자로 검토',r)
    assert s['fields']['budget_million']==1000 and s['fields']['region']=='11305'
    assert '지역' not in s['clarification']['prompt'][:20]


@pytest.mark.parametrize('text',['준수율-5%','준수율120%','대상 비중101%','면제율-1%','13개월 동안','0개월 동안'])
def test_invalid_physical_inputs_do_not_calculate(text):
    r=resources();s=ask(new_state(),'서울 강남구 2026-11-09부터 일주일 동안 평일에만 차량2부제',r)
    s=ask(s,CONFIRM,r)
    s=ask(s,text,r)
    assert s['result'] is None and s['clarification']


@pytest.mark.parametrize('text',['공휴일은 제외','출퇴근 시간만','격주로 시행','월요일만 시행'])
def test_unimplemented_schedule_cannot_silently_calculate_weekdays(text):
    r=resources();s=ask(new_state(),'서울 강남구 2026-11-09부터 일주일 동안 평일에만 차량2부제',r)
    s=ask(s,CONFIRM,r);s=ask(s,text,r)
    assert s['result'] is None and '적용되지 않았습니다' in s['clarification']['prompt']
    s=ask(s,'평일만 시행',r)
    assert s['result']


def test_generative_fixed_quantities_cannot_reinterpret_capacity(monkeypatch):
    from clicomap.assistant import provider
    monkeypatch.setattr(provider,'request_json',lambda *a,**k:dict(route='portfolio',updates=[
        dict(key='bus_quantity',value=100,quote='버스100대'),dict(key='execution_mode',value='fixed',quote='버스100대')]))
    route,patch=llm_patch('버스100대',{},resources()['regions'],object())
    assert 'bus_quantity' not in patch and 'execution_mode' not in patch


@pytest.mark.parametrize('text',['준수율70%~90%','준수율70% 또는90%','준수율70%, 준수율90%'])
def test_ambiguous_participation_does_not_reuse_old_value_and_can_be_resolved(text):
    r=resources();s=ask(new_state(),'서울 강남구 2026-11-09부터 일주일 동안 평일에만 차량2부제',r)
    s=ask(s,CONFIRM,r);s=ask(s,text,r)
    assert s['result'] is None and '여러 값' in s['clarification']['prompt']
    s=ask(s,'준수율80%',r)
    assert s['result'] and s['fields']['traffic_compliance_pct']==80


def test_explicit_correction_and_region_only_reply_preserve_other_constraints():
    r=resources();s=ask(new_state(),'서울 강남구 2026-11-09부터 일주일 동안 평일에만 차량2부제',r)
    s=ask(s,CONFIRM,r);s=ask(s,'준수율50% 말고80%',r)
    assert s['result'] and s['fields']['traffic_compliance_pct']==80
    s=ask(s,'울산 남구',r)
    assert s['fields']['region']=='31140' and s['fields']['days']==7 and s['fields']['traffic_compliance_pct']==80
    assert s['result']


@pytest.mark.parametrize('question',[
    '서울 강남구에서 2026-11-09부터 일주일 동안 평일에만 차량 운행제한. 차량 활동20% 감소',
    '서울 강남구에서 2026-11-09부터 일주일 동안 평일에만 사업장 가동조정. 사업장 활동10% 감소',
    '서울 강남구에서 2026-11-09부터 일주일 동안 평일에만 차량 운행제한과 사업장 가동조정. 차량 활동20% 감소, 사업장 활동10% 감소'])
def test_weekday_calendar_applies_to_other_explicit_activity_scenarios(question):
    r=resources();s=ask(new_state(),question,r)
    assert s['result'],s['clarification']
    request=s['result']['document']['request']
    assert request['schedule_version']=='explicit_active_dates_v1' and request['days']==7
    assert all(row['active_days']==5 for row in request['candidates'])
    assert validate_result(s['result'])==s['result']


@pytest.mark.parametrize('text',['차량2부제와 사업장 가동조정을 동시에 비교','차량2부제 NOx10% 감소'])
def test_incompatible_effect_mechanisms_require_clarification(text):
    s=ask(new_state(),'서울 강남구 2026-11-09부터 일주일 동안 평일에만 '+text,resources())
    assert s['result'] is None and s['clarification']


@pytest.mark.parametrize('text',['2026년11월9일','2028년2월29일','2026년12월31일'])
def test_full_korean_date_is_not_a_duration(text,monkeypatch):
    from clicomap.assistant import provider
    _,f,issues=local(text,resources()['regions'])
    assert not issues and 'days' not in f
    monkeypatch.setattr(provider,'request_json',lambda *a,**k:dict(route=None,updates=[dict(key='days',value=9,quote=text)]))
    assert 'days' not in llm_patch(text,{},resources()['regions'],object())[1]


@pytest.mark.parametrize('wording',[
    '배출 자료 관측일은 2026-08-10이고 시행 시작일은 2027-01-04입니다. 시행기간 5일입니다.',
    '2027-01-04부터 5일간 시행. 2026-08-10은 관측일입니다.',
])
def test_reference_date_can_precede_or_follow_the_scenario_date(wording):
    r=resources()
    text='서울 강남구 승용차 운행제한. '+wording
    route,fields,issues=local(text,r['regions'])
    assert route=='comparison' and not issues
    assert fields==dict(region='11680',days=5,group='short',policy='vehicle_restriction',start='2027-01-04')


@pytest.mark.parametrize(('wording','quote'),[
    ('확정 집행일은 2025년 9월 이후입니다.','2025년 9월'),
    ('2025-09-01이 실제 지급일입니다.','2025-09-01'),
    ('청구일은 2025-08-22, 변경 계약일은 2025-09-01입니다.','2025-09-01'),
])
def test_accounting_date_is_not_a_policy_start_when_the_provider_suggests_one(wording,quote,monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.extraction_grounding import capture_audit

    monkeypatch.setattr(provider,'request_json',lambda *_a,**_k:dict(route=None,
        updates=[dict(key='start',value='2025-09-01',quote=quote)]))
    regions=resources()['regions']
    _,fields,issues=local(wording,regions)
    assert not issues and 'start' not in fields and 'year' not in fields
    with capture_audit() as audit:
        _,updates=llm_patch(wording,{},regions,object())
    assert 'start' not in updates and audit[0]['status']=='ignored'


def test_accounting_date_range_cannot_replace_an_explicit_policy_window(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.extraction_grounding import capture_audit

    window='2027년 6월부터 2027년 7월까지'
    text=f'청구일은 2025-09-01~2025-10-01입니다. 서울 강남구 승용차 운행제한을 {window} 시행합니다.'
    regions=resources()['regions']
    _,fields,issues=local(text,regions)
    assert not issues and fields['start']=='2027-06-01' and fields['period_months']==2
    monkeypatch.setattr(provider,'request_json',lambda *_a,**_k:dict(route=None,
        updates=[dict(key='start',value='2027-06-01',quote=window)]))
    with capture_audit() as audit:
        _,updates=llm_patch(text,{},regions,object())
    assert updates['start']=='2027-06-01'
    assert not any(row['status']=='rejected' and row['key']=='start' for row in audit)


def test_source_date_requires_start_then_a_date_only_reply_runs_existing_scenario(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.reporting.calculation_record import build

    r=resources()
    start_reply='2027년 1월 4일이에요.'
    original=('서울 강남구에서 승용차를 5일간 운행제한합니다. 도로 교통량 측정일은 2026-08-10입니다. '
              'NOx 순감축률 12%. 초기비 200만원, 일당 운영비 100만원, 일당 절감액 0원.')
    calls=[]
    def extract(_instructions,payload,_schema,**_options):
        calls.append(payload['question'])
        return dict(route=None,updates=[dict(key='start',value='2027-01-04',quote='2027년 1월 4일'),
                                       dict(key='year',value=2027,quote='2027년 1월 4일')])

    monkeypatch.setattr(provider,'request_json',extract)
    draft=ask(None,original,r,use_llm=True,config=object())
    assert draft['pending_recheck']['keys']==['start'] and not calls
    assert draft['fields']['days']==5 and 'start' not in draft['fields'] and not draft['result']
    final=ask(draft,start_reply,r,use_llm=True,config=object())
    assert calls==[start_reply] and final['interpreter']=='compatible_llm'
    assert final['extraction']['ai_updates']=={'start':'2027-01-04'} and not final['clarification']
    result=final['result']
    validate_result(result)
    assert result['document']['request']['start']=='2027-01-04' and result['document']['request']['days']==5
    assert [row['value'] for row in result['metrics']]==pytest.approx([.6,7])
    inputs,equations,outputs=build(result)
    assert any('2027-01-04 ~ 2027-01-08 · 달력 5일 · 실제 시행 5일'==row.expression for row in inputs)
    assert any('365 × (5/365)'==row.expression and row.analysis_value=='5 t' for row in equations)
    assert any('2 + 5 × (1 − 0)'==row.expression and row.analysis_value=='7 백만원' for row in equations)
    assert [row.expression for row in outputs]==['0.6 t','7 백만원']


def test_ai_literal_source_date_is_rejected_without_discarding_verified_duration(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.extraction_grounding import capture_audit

    text=('서울 강남구 승용차 운행제한. 자료 관측일은 2026-08-10이고 '
          '시행 시작일은 2027-01-04입니다. 시행기간 5일입니다.')
    def proposals(value,quote):
        return dict(route='comparison',updates=[dict(key='start',value=value,quote=quote),
                                                dict(key='days',value=5,quote='시행기간 5일')])

    monkeypatch.setattr(provider,'request_json',lambda *_a,**_k:proposals('2026-08-10','2026-08-10'))
    with capture_audit() as audit:
        assert llm_patch(text,{},resources()['regions'],object())[1]=={'days':5}
        assert any(row['status']=='rejected' and row['key']=='start' for row in audit)
    monkeypatch.setattr(provider,'request_json',lambda *_a,**_k:proposals('2027-01-04','시행 시작일은 2027-01-04'))
    assert llm_patch(text,{},resources()['regions'],object())[1]==dict(start='2027-01-04',days=5)


@pytest.mark.parametrize('retry_times_out',[False,True])
def test_explicit_schedule_omission_rechecks_only_missing_fields(monkeypatch,retry_times_out):
    from clicomap.assistant import provider

    text='서울 강남구 승용차 운행제한. 2027-01-06부터 3일간 시행. 2026-08-10은 관측일입니다.'
    config=provider.Connection(provider.GROQ_BASE_URL,'demo','fake-key')
    calls=[]

    def extract(_instructions,payload,_schema,**_options):
        calls.append(payload)
        if len(calls)==1:
            return dict(route=None,updates=[dict(key='days',value=3,quote='3일간')])
        if retry_times_out:
            raise provider.ProviderError('timeout')
        return dict(route=None,updates=[dict(key='start',value='2027-01-06',quote='2027-01-06부터'),
                                        dict(key='days',value=3,quote='3일간')])

    monkeypatch.setattr(provider,'request_json',extract)
    state=ask(None,text,resources(),use_llm=True,config=config)
    assert len(calls)==2 and calls[0]['question']==calls[1]['question']==text
    assert [row['key'] for row in calls[1]['previous_validation']]==['start']
    assert state['fields']['start']=='2027-01-06' and state['fields']['days']==3
    assert '시행 강도' in state['clarification']['prompt']
    assert state['extraction']['interpreter']=='compatible_llm'
    expected={'days':3} if retry_times_out else {'start':'2027-01-06','days':3}
    assert state['extraction']['ai_updates']==expected
    assert any(row['key']=='start' and row['status']=='omitted' for row in state['extraction']['proposals'])


def test_ai_route_cannot_turn_an_activity_reply_into_a_new_investment(monkeypatch):
    from clicomap.assistant import conversation
    r=resources();s=ask(new_state(),'울산 남구에서 이틀 동안 차량 운행제한과 사업장 가동조정을 비교해줘',r)
    monkeypatch.setattr(conversation,'llm_patch',lambda *a,**kw:('portfolio',{}))
    s=ask(s,'차량 활동20% 감소, 사업장 활동10% 감소',r,use_llm=True,config=object())
    assert s['route']=='comparison' and s['fields']['region']=='31140' and s['fields']['days']==2
    assert s['result'] and len(s['result']['document']['candidates'])==2


def test_bare_site_capacity_answer_does_not_need_another_ai_guess(monkeypatch):
    from clicomap.assistant import conversation
    r=resources();s=ask(new_state(),'서울 강남구 예산5억원 3년 정책 조합 NOx 최대',r)
    s=ask(s,'현장 물량을 입력할게요',r)
    def forbidden(*a,**kw):raise AssertionError('Deterministic capacity reply must not call AI')
    monkeypatch.setattr(conversation,'llm_patch',forbidden)
    s=ask(s,'버스100대',r,use_llm=True,config=object())
    assert s['fields']['bus_capacity']==100 and not s['fields'].get('execution_focus')


@pytest.mark.parametrize('start,days,end',[
    ('2027-01-01',31,'2027-01-31'),('2028-02-01',29,'2028-02-29'),('2026-11-09',30,'2026-12-08')])
def test_calendar_month_is_not_a_fixed_thirty_days(start,days,end):
    r=resources();s=ask(new_state(),f'서울 강남구 {start}부터 한 달 동안 매일 차량2부제',r)
    s=ask(s,CONFIRM,r)
    assert s['result'],s['clarification']
    request=s['result']['document']['request']
    assert request['days']==days and request['candidates'][1]['active_dates'][-1]==end


@pytest.mark.parametrize('text',['한두 달 동안','두세 개월 동안'])
def test_approximate_month_range_is_clarified(text):
    r=resources();s=ask(new_state(),'서울 강남구 2026-11-09부터 평일에만 차량2부제 '+text,r)
    assert s['result'] is None and '범위' in s['clarification']['prompt']
    s=ask(s,'일주일 동안',r);s=ask(s,CONFIRM,r)
    assert s['result'] and s['result']['document']['request']['days']==7


def test_excluded_alternating_policy_is_not_replaced_by_another_sector():
    r=resources();s=ask(new_state(),'서울 강남구 2026-11-09부터 일주일 동안 평일에만 차량2부제',r)
    s=ask(s,CONFIRM,r);s=ask(s,'2부제 제외',r)
    assert s['result'] is None and '다른 정책을 자동으로 선택하지 않습니다' in s['clarification']['prompt']
    assert 'traffic_scheme' not in local('12부제 시행',r['regions'])[1]


@pytest.mark.parametrize('text,days',[('2주 동안',14),('두 주로 늘려줘',14),('기간14일, 준수율50%',14),('일주일 말고 이틀 동안',2),('14일 동안 말고7일 동안',7)])
def test_natural_duration_changes_are_not_silently_ignored(text,days):
    r=resources();s=ask(new_state(),'서울 강남구 2026-11-09부터 일주일 동안 매일 차량2부제',r)
    s=ask(s,CONFIRM,r);s=ask(s,text,r)
    assert s['result'],s['clarification']
    assert s['fields']['days']==days and s['result']['document']['request']['days']==days


@pytest.mark.parametrize('text',['2~3주 동안','차량2일, 사업장3일','7일 또는14일 동안'])
def test_conflicting_policy_durations_do_not_select_one(text):
    r=resources();s=ask(new_state(),'서울 강남구 2026-11-09부터 일주일 동안 매일 차량2부제',r)
    s=ask(s,CONFIRM,r);s=ask(s,text,r)
    assert s['result'] is None and s['clarification']


@pytest.mark.parametrize('text',['부산 남구','부산남구에서 다시 계산','부산광역시 남구'])
def test_missing_province_cannot_fall_back_to_another_provinces_district(text):
    _,fields,issues=local(text,resources()['regions'])
    assert 'region' not in fields and issues


def test_date_confirmation_with_sentence_punctuation_is_not_an_indoor_number():
    r=resources();s=ask(new_state(),'서울 강남구에서 차량2부제를 평일에만 일주일 동안 하면 얼마나 줄어?',r)
    s=ask(s,'2026년11월9일부터 시작. 대상 비중80%, 면제율10%, 준수율75%, 순주행 감소율60%',r)
    assert s['result'] and 'initial_ug_m3' not in s['fields']

"""Realistic temporal requests and preservation of decisions across followups."""
from pathlib import Path
import json
import pytest
from clicomap.assistant.conversation import new_state,respond
from clicomap.assistant.portfolio_parse import CONFIRM
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.calendar_intake import extract
from calendar_support import resources

ROOT=Path(__file__).resolve().parents[1]
TEMPORAL=json.loads((ROOT/'data/evaluations/2026-10-29/temporal_holdouts.json').read_text('utf-8'))['questions']
PROXIES=json.loads((ROOT/'data/evaluations/2026-10-29/proxy_consent_holdouts.json').read_text('utf-8'))['questions']
BASE='서울 강남구에서2026-11-01부터6개월간 LNG 보일러100대를 교체하는 효과를 계산해줘'


def ask(s,q,r):return respond(s,q,r,today='2026-10-29')


def calculation():
    r=resources();s=ask(new_state(),BASE,r)
    assert CONFIRM in s['clarification']['choices']
    return ask(s,CONFIRM,r),r


def test_boiler_start_month_retains_precision_and_compares_same_annual_ledger():
    r=resources()
    s=ask(None,'서울 강남구에서 친환경 보일러 80대를 2027년 10월부터 교체하면 겨울 석 달과 연간 감축량을 각각 보고 싶어요.',r)
    assert s['fields']['start_month']=='2027-10' and 'start' not in s['fields']
    assert CONFIRM in s['clarification']['choices']
    result=ask(s,CONFIRM,r)
    validate_result(result['result'])
    tables=result['result']['tables']['겨울·첫 12개월 감축']
    nox=next(row for row in tables if row['물질']=='NOx' and row['연료분포']=='전국 월별 비중')
    assert (nox['겨울_시작'],nox['겨울_종료'])==('2027-12-01','2028-02-29')
    assert nox['겨울_감축_kg']==pytest.approx(25.55648,abs=.005)
    assert nox['연간_감축_kg']==pytest.approx(46.46,abs=.01)
    from clicomap.reporting.calculation_record import build
    from clicomap.reporting.worked_model import substitutions
    applied,equations,outputs=build(result['result'],worked=substitutions(result['result']))
    assert '월 계산 기준일 2027-10-01' in applied[0].expression
    assert [row.expression for row in outputs]==['25.56 kg','46.46 kg'] and len(equations)==2
    changed=ask(result,'2027년 10월 15일로 시작일을 바꿔줘.',r)
    assert changed['result']['document']['request']['start']=='2027-10-15'
    assert changed['fields']['boiler_quantity']==80 and 'start_month' not in changed['fields']


def test_winter_and_twelve_month_wording_does_not_require_phased_plan_inputs():
    r=resources()
    s=ask(None,'서울 강남구의 LNG 보일러 80대 교체 시작은 2027-10이고, 동절기와 첫 12개월 누적 감축량을 따로 보여주세요.',r)
    assert s['route']=='portfolio' and s['fields']['start_month']=='2027-10'
    assert CONFIRM in s['clarification']['choices']
    assert ask(s,CONFIRM,r)['result']['kind']=='calendar'


@pytest.mark.parametrize('item',TEMPORAL,ids=lambda r:r['id'])
def test_frozen_temporal_requests_keep_real_windows_and_recheck_actual_gaps(item):
    r=resources();s=ask(new_state(),item['question'],r)
    if CONFIRM in (s.get('clarification') or {}).get('choices',[]):s=ask(s,CONFIRM,r)
    held={'T01','T11','T15','T16','T21','T22','T23','T24'}
    if item['id'] in held:
        assert not s['result'] and s['clarification']
        if item['id']=='T24':assert s['fields']['unmodeled_conditions']=='ozone'
        if item['id']=='T23':assert s['fields']['sox_minimum_tonnes']==0 and 'SOx' in s['clarification']['prompt']
        return
    assert s['result'] and s['result']['kind']=='calendar',s.get('clarification')
    assert validate_result(s['result'])==s['result']
    doc=s['result']['document'];req=doc['request']
    if item['id'] in {'T09','T10'}:assert req['end']=='2028-04-30' and req['mode']=='min_cost'
    if item['id']=='T18':assert req['mode']=='min_cost' and req['bus_capacity']==0 and req['budget_krw'] is None
    if item['id']=='T20':assert req['bus_capacity']==req['boiler_capacity']==0 and all(p['quantities']==[0,0] for p in doc['candidates'])
    if item['id']=='T13':assert req['lead_months']==3 and req['lead_days'] is None
    if item['id']=='T17':assert doc['candidates'][0]['public_cost_krw']==60_000_000


def test_changing_month_count_replaces_the_old_end_and_does_not_leave_a_hidden_annual_horizon():
    s,r=calculation();s=ask(s,'기간을3개월로 바꿔줘',r)
    assert s['result'],s['clarification']
    q=s['result']['document']['request'];assert q['end']=='2027-01-31' and q['start']=='2026-11-01'
    assert not {'years','days','calendar_end'}&s['fields'].keys() and s['fields']['period_months']==3
    s=ask(s,'2026-12-01부터2027-02-15까지로 바꿔줘',r)
    assert s['result'],s['clarification']
    assert s['result']['document']['request']['end']=='2027-02-15' and 'period_months' not in s['fields']


def test_new_preparation_unit_replaces_the_old_unit_in_both_directions():
    s,r=calculation();s=ask(s,'설치 준비는3개월이야',r)
    assert s['result'],s['clarification']
    assert s['result']['document']['unit_response']['calendar']['active_start']=='2027-02-01'
    s=ask(s,'설치 준비는90일로 바꿔줘',r)
    assert s['result'],s['clarification']
    q=s['result']['document']['request'];assert q['lead_days']==90 and q['lead_months'] is None


@pytest.mark.parametrize('ambiguous',['기간은6~12개월','한두 달 정도로','기간은1.3년','설치 준비는90일과3개월이야'])
def test_a_budget_change_or_proxy_confirmation_cannot_resolve_an_ambiguous_date(ambiguous):
    s,r=calculation();s=ask(s,ambiguous,r)
    assert not s['result'],s['fields']
    for followup in ('예산1억원',CONFIRM):
        s=ask(s,followup,r);assert not s['result'] and s['clarification']


@pytest.mark.parametrize('item',PROXIES,ids=lambda r:r['id'])
def test_proxy_permission_comes_from_an_affirmative_clause_not_a_word_inside_refusal(item):
    r=resources();s=ask(new_state(),BASE,r);s=ask(s,item['question'],r)
    if item['affirmative_proxy_consent']:assert s['result'] and s['result']['kind']=='calendar'
    else:assert not s['result']


def test_observed_only_is_preserved_after_a_previous_confirmation_and_later_changes():
    s,r=calculation();s=ask(s,'대용값 가정을 사용하지 말아줘',r)
    for followup in ('예산1억원','기간은3개월'):
        assert not s['result'] and s['fields']['evidence_preference']=='observed_only'
        s=ask(s,followup,r)
    assert not s['result'] and 'portfolio_basis' not in s['fields']
    s=ask(s,CONFIRM,r);assert s['result'] and s['fields']['evidence_preference']=='scenario_allowed'


def test_date_tokens_are_not_mistaken_for_month_ranges_and_compound_years_are_not_truncated():
    f,issues,_=extract('2026-11-01부터6개월간 평가')
    assert f['period_months']==6 and not issues
    assert extract('1년6개월간 평가')[0]['period_months']==18
    assert extract('2026년11월15일부터2027년4월10일까지 평가')[0]['calendar_end']=='2027-04-10'


def test_complete_months_include_the_last_day_without_assuming_a_season_or_a_district():
    r = resources()
    s = ask(new_state(), '경기 성남시 시설 교체 시기를 내년 봄이라고만 정했습니다. 월별 비용 전에 무엇을 확인하나요?', r)
    assert 'start' not in s['fields']
    s = ask(s, '2027년 4월부터 6월까지입니다.', r)
    assert s['fields']['start'] == '2027-04-01'
    assert s['fields']['calendar_end'] == '2027-06-30'
    assert s['fields']['period_months'] == 3
    assert not s['result'] and s['pending_recheck']['keys'] == ['region']
    assert '2027-06-30' in s['messages'][-1]['content']
    fields, issues, _ = extract('2027년 12월부터 2028년 2월까지')
    assert not issues and fields['calendar_end'] == '2028-02-29'
    assert extract('2027년 12월부터 2월까지')[1]


def test_monthly_window_updates_the_evaluated_calendar_and_keeps_fixed_policy_inputs():
    s, r = calculation()
    s = ask(s, '2027년 4월부터 6월까지로 변경해줘', r)
    assert s['result'], s['clarification']
    request = s['result']['document']['request']
    assert (request['start'], request['end'], request['boiler_quantity']) == ('2027-04-01', '2027-06-30', 100)


def test_confirmed_assumptions_describe_actual_inputs_and_skip_an_unused_vehicle():
    r=resources();s=ask(new_state(),BASE+' 연간 연료량2000m³ 기존 효율70% 설치 준비0일',r)
    prompt=s['clarification']['prompt']
    assert '2000.0m³' in prompt and '70%' in prompt and '준비기간 0일' in prompt
    assert '차량 제작군' not in prompt


def test_an_llm_cannot_reintroduce_one_year_after_a_literal_one_year_six_month_window(monkeypatch):
    from clicomap.assistant import provider
    monkeypatch.setattr(provider,'request_json',lambda *args,**kwargs:dict(route='portfolio',updates=[dict(key='years',value=1,quote='1년')]))
    q='서울 강남구에서2026-11-01부터1년6개월간 LNG 보일러100대를 교체하는 효과를 계산해줘'
    s=respond(new_state(),q,resources(),use_llm=True,config=object(),today='2026-10-29')
    assert s['fields']['period_months']==18 and 'years' not in s['fields']
    assert 'years' not in s['extraction']['ai_updates']
    assert any(p['key']=='years' and p['status']=='ignored' for p in s['extraction']['proposals'])


def test_observed_only_still_allows_an_actual_published_energy_record_lookup():
    from clicomap.data_access.shore_power import load_shore_power
    s,r=calculation();r['shore']=load_shore_power()
    s=ask(s,'실측만 사용해줘',r);assert not s['result']
    s=ask(s,'나라호2023년 육상전력 사용량과 요금 기록을 보여줘',r)
    assert s['result'] and s['result']['kind']=='shore',s.get('clarification')
    assert s['fields']['evidence_preference']=='observed_only'
    assert validate_result(s['result'])==s['result']


@pytest.mark.parametrize('refusal',['대용값 사용하지 마','가정은 쓰지 말고 검토해줘','대용치 사용 금지','대용값 가정 동의를 취소할게'])
def test_common_proxy_refusal_forms_persist_after_a_later_budget_change(refusal):
    s,r=calculation();s=ask(s,refusal,r);assert not s['result']
    s=ask(s,'예산1억원',r)
    assert not s['result'] and s['fields']['evidence_preference']=='observed_only'

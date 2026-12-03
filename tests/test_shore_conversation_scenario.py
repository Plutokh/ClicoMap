from copy import deepcopy
import json
import pytest

from clicomap.assistant.conversation import new_state,respond,exports
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.shore_intake import CONFIRM,ENERGY,TIME,ENERGY_ONLY
from shore_conversation_support import QUESTION,resources


def ask(state,text,r):return respond(state,text,r,today='2026-11-04')


def calculated(question=QUESTION):
    r=resources();s=ask(new_state(),question,r)
    assert not s['result'] and CONFIRM in s['clarification']['choices'],s['clarification']
    s=ask(s,CONFIRM,r)
    assert s['result'],s['clarification']
    return s,r


def test_explicit_other_site_demand_reaches_the_existing_nonlinear_load_model_and_replay():
    s,r=calculated();result=s['result'];d=result['document'];x=d['results']
    assert d['request']['profile_use']=='other_site_proxy' and d['electricity_kwh']==1000 and d['period_hours']==48
    expected_kg=1000/.9*(.4*236.4+.6*(204.4+190.5)/2)/1000
    assert x['fuel_kg']==pytest.approx(expected_kg) and x['fuel_l']==pytest.approx(expected_kg/.8504)
    assert x['shore_cost_krw']==200000 and x['energy_cost_difference_krw']==pytest.approx(expected_kg/.8504*1500-200000)
    assert d['request']['year']==2023 and d['shore_price_year']==d['fuel_price_year']==2027
    assert x['net_nox_kg'] is x['pm25_kg'] is x['capex_krw'] is None
    assert validate_result(result)==result and json.loads(exports(result)['json'])==result
    assert '나라호 2023년 발표 기록은' not in result['summary']
    from clicomap.reporting.calculation_record import build

    inputs, equations, outputs = build(result)
    assert '1,000 kWh · 90%' in inputs[0].expression
    assert '0.4 × 236.4 + 0.6 × 197.45' in equations[0].expression
    assert equations[-1].analysis_value == f'{x["energy_cost_difference_krw"]:,.0f} 원'
    assert outputs[-1].expression == f'{x["energy_cost_difference_krw"]:,.0f}원'


def test_followup_edits_preserve_other_inputs_and_the_earlier_frozen_result():
    s,r=calculated();before=deepcopy(s['result'])
    s=ask(s,'발전효율80%로 바꿔줘',r)
    assert s['result'],s['clarification']
    d=s['result']['document'];assert d['request']['generator_efficiency']==.8
    assert d['request']['electricity_kwh']==1000 and d['request']['fuel_price_krw_l']==1500
    assert s['history'][-1]['result']==before and validate_result(before)==before
    s=ask(s,'연료 단가1000원/L로 바꾸면?',r)
    assert s['result'] and s['result']['document']['request']['fuel_price_krw_l']==1000


def test_ambiguous_shares_require_a_basis_and_time_shares_are_converted_not_copied():
    q=QUESTION.replace('전력량40%','40%').replace('전력량60%','60%')
    r=resources();s=ask(new_state(),q,r)
    assert not s['result'] and set(s['clarification']['choices'])=={ENERGY,TIME},s['clarification']
    s=ask(s,TIME,r);assert CONFIRM in s['clarification']['choices']
    s=ask(s,CONFIRM,r);assert s['result'],s['clarification']
    d=s['result']['document'];a,b=d['segments']
    assert a['hours']/d['results']['hours']==pytest.approx(.4)
    assert a['electric_kwh']/d['electricity_kwh']==pytest.approx(.25*.4/(.25*.4+.625*.6))
    assert a['electric_kwh']/d['electricity_kwh']!=pytest.approx(.4)
    assert a['hours']+b['hours']<=48


@pytest.mark.parametrize('replacement',['부하20%에서 전력량40%, 부하62.5%에서 전력량60%',
    '부하110%에서 전력량40%, 부하62.5%에서 전력량60%',
    '부하25%에서 전력량50%, 부하62.5%에서 전력량60%',
    '부하25%에서 전력량50%, 부하62.5%에서'])
def test_invalid_or_incomplete_plan_does_not_revert_to_the_previous_valid_plan(replacement):
    s,r=calculated();previous=deepcopy(s['result'])
    s=ask(s,replacement,r);assert not s['result'] and s.get('pending_recheck'),s['clarification']
    s=ask(s,'전기200원/kWh로 바꿔줘',r)
    assert not s['result'] and s.get('pending_recheck')
    s=ask(s,'부하50%에서 전력량100%',r)
    assert s['result'],s['clarification']
    assert s['history'][-1]['result']==previous


def test_matching_price_year_is_required_and_not_borrowed_from_the_technology_year():
    r=resources();s=ask(new_state(),QUESTION.replace(', 모든 가격2027년',''),r)
    assert not s['result'] and '가격 기준연도' in s['clarification']['prompt']
    s=ask(s,'모든 가격2027년',r);assert CONFIRM in s['clarification']['choices']
    s=ask(s,CONFIRM,r);assert s['result'],s['clarification']
    assert s['result']['document']['fuel_price_year']==2027


def test_zero_price_and_negative_savings_remain_distinct_from_missing_prices():
    s,_=calculated(QUESTION.replace('연료1500원/L','연료0원/L'))
    x=s['result']['document']['results'];assert x['fuel_cost_krw']==0 and x['energy_cost_difference_krw']==-200000
    s,_=calculated(QUESTION.replace('연료1500원/L, 전기200원/kWh, 모든 가격2027년.',''))
    assert s['result']['document']['results']['energy_cost_difference_krw'] is None
    assert all(m['value'] is not None for m in s['result']['metrics'])


def test_supply_side_nox_is_not_silently_subtracted_as_a_consumption_factor():
    r=resources();s=ask(new_state(),QUESTION+' 전력 NOx계수0.02kg/kWh',r)
    assert not s['result'] and '소비단' in s['clarification']['prompt']
    s=ask(s,'소비단 전력 NOx계수0.02kg/kWh',r)
    assert CONFIRM in s['clarification']['choices']
    s=ask(s,CONFIRM,r);assert s['result'],s['clarification']
    assert s['result']['document']['results']['net_nox_kg']<0


def test_a_public_budget_is_not_a_complete_investment_test_without_capital_costs():
    r=resources();s=ask(new_state(),QUESTION+' 예산1억원 이내에서 검토',r)
    assert not s['result'] and ENERGY_ONLY in s['clarification']['choices'],s['clarification']
    s=ask(s,ENERGY_ONLY,r);s=ask(s,CONFIRM,r)
    assert s['result'] and s['fields']['budget_million']==100,s['clarification']
    assert '예산의 사업 실행 가능성과 별도' in s['result']['summary']
    assert s['result']['document']['results']['capex_krw'] is None


def test_legacy_public_record_query_is_unchanged():
    r=resources();s=ask(new_state(),'나라호 2023년 육상전력 공개 기록을 보여줘',r)
    assert s['result'] and s['result']['document']['request']['profile_use']=='published_case'
    assert s['result']['metrics'][0]['value']==462204


def test_public_record_switch_discards_the_other_site_assumptions_without_altering_history():
    s,r=calculated();before=deepcopy(s['result'])
    s=ask(s,'이번에는 나라호2022년 공개 기록을 보여줘',r)
    assert s['result'],s['clarification']
    assert s['result']['document']['request']['profile_use']=='published_case'
    assert 'shore_kwh' not in s['fields'] and 'shore_proxy_basis' not in s['fields']
    assert s['history'][-1]['result']==before
    s=ask(s,'자체 육상전력 전력량2000kWh로 비교해줘',r)
    assert not s['result'] and '정격' in s['clarification']['prompt']


def test_particle_wordings_and_explicit_hour_period_are_editable():
    s,r=calculated()
    for q in ['발전효율을80%로 바꿔줘','연료 단가를1000원/L로 바꿔줘','전기요금을150원/kWh로 바꿔줘','분석기간을24시간으로 바꿔줘']:
        s=ask(s,q,r);assert s['result'],(q,s['clarification'])
    req=s['result']['document']['request']
    assert req['generator_efficiency']==.8 and req['fuel_price_krw_l']==1000
    assert req['shore_cost_krw']==150000 and req['period_hours']==24


def test_real_measurements_only_cannot_be_overridden_by_a_proxy_confirmation():
    s,r=calculated();s=ask(s,'이제 실측 자료만 사용해줘',r)
    assert not s['result']
    s=ask(s,CONFIRM,r)
    assert not s['result'] and '실측' in s['clarification']['prompt']


def test_nox_nonincrease_needs_grid_emissions_and_a_failed_target_is_never_recommended():
    r=resources();s=ask(new_state(),'부산항에서 '+QUESTION+' NOx도 증가하면 안 돼',r)
    assert not s['result'] and '순감축량' in s['clarification']['prompt']
    assert s['fields']['nox_minimum_tonnes']==0
    s=ask(s,'소비단 전력 NOx계수0.02kg/kWh',r);s=ask(s,CONFIRM,r)
    assert s['result'],s['clarification']
    assert s['result']['tables']['명시 목표의 판정'][0]['판정']=='미충족'
    assert '목표에 미달' in s['result']['summary']
    s=ask(s,'소비단 전력 NOx계수0kg/kWh',r)
    assert s['result'] and s['result']['tables']['명시 목표의 판정'][0]['판정']=='조건부 충족'


def test_unsupported_pollutant_target_is_preserved_not_assumed_zero():
    r=resources();s=ask(new_state(),QUESTION+' PM2.5도 증가하면 안 돼',r)
    assert not s['result'] and s['fields']['pm25_minimum_tonnes']==0
    s=ask(s,CONFIRM,r)
    assert not s['result'] and s['fields']['pm25_minimum_tonnes']==0
    assert '해당 물질' in s['clarification']['prompt']


def test_export_and_saved_history_keep_load_basis_budget_scope_and_replay(tmp_path):
    from clicomap.dashboard.conversation_history import HistoryStore,new_id
    q=QUESTION.replace('전력량40%','시간40%').replace('전력량60%','시간60%')+' 예산1억원'
    r=resources();s=ask(new_state(),q,r);s=ask(s,ENERGY_ONLY,r);s=ask(s,CONFIRM,r)
    result=s['result'];assert result,s['clarification']
    out=exports(result);assert '부하별 공급과 연료' in out['html'] and '원래 예산' in out['html']
    csv=out['csv'].decode('utf-8-sig')
    assert '시간비중×부하율' in csv and '원래 예산' in csv and '설치 정산비' in csv
    store=HistoryStore(tmp_path/'shore.sqlite3');owner,thread=new_id(),new_id()
    store.save(owner,thread,s,{},s['messages'])
    saved=HistoryStore(tmp_path/'shore.sqlite3').load(owner,thread)
    assert exports(saved['state']['result'])==out


def test_supply_factor_edit_revokes_the_previous_consumption_boundary():
    s,r=calculated(QUESTION+' 소비단 전력 NOx계수0.001kg/kWh')
    s=ask(s,'생산단 전력 NOx계수0.002kg/kWh로 바꿔줘',r)
    assert not s['result'] and '소비단' in s['clarification']['prompt']


def test_mock_llm_cannot_change_physical_inputs_or_invent_proxy_consent(monkeypatch):
    from clicomap.assistant import provider
    monkeypatch.setattr(provider,'request_json',lambda *a,**k:dict(route='shore',updates=[
        dict(key='shore_kwh',value=9999.,quote='전력량1000kWh'),
        dict(key='shore_proxy_basis',value='references_confirmed',quote='한 선박')]))
    s=respond(new_state(),QUESTION,resources(),today='2026-11-04',use_llm=True,config=object())
    assert not s['result'] and CONFIRM in s['clarification']['choices']
    assert s['fields']['shore_kwh']==1000 and 'shore_proxy_basis' not in s['fields']

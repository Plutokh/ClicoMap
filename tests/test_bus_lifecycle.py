"""Check sourced terms and changed retirement schedules against the model record."""

import json

import pytest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.planning.bus_lifecycle import ADVANCE_ALL, CAPSS_CHOICE, ELECTRIC, GRANT_RATES, GRANT_TERMS, OPERATE_TO_END, assess
from clicomap.reporting.calculation_record import build


REGIONS = [{'code':'46150','name':'전라남도 순천시'}, {'code':'46230','name':'전라남도 광양시'}]
INTRO = '전남 순천시입니다. 농촌 마을버스에 배출저감 장치를 달거나 차량을 교체하려 합니다. '
COMPARE = INTRO+'교체 한 대와 장치 세 대 중 향후 4년 감축량과 정비비가 어떻게 다르나요?'
EARLY = '차령이 높은 두 대는 2년만 더 운영할 거예요.'
RATES = '교체 대당 연간 PM10 감축량 15kg, 장치 대당 연간 PM10 감축량 6kg. 교체 대당 연간 정비비 80만원, 장치 대당 연간 정비비 120만원.'
CROSS = '누적 배출효과가 교차하는 시점이 있는지 보고 싶어요.'
RETIREMENT = '차량 폐차 예정일이 2년 당겨지면 장치를 먼저 설치한 비용을 어떻게 반영하죠?'
INSTALL = '장치 대당 설치비 600만원, 장치 설치비 배분 기간 48개월.'
SUBSIDY = '장치 대당 실제 지급 보조금 400만원'
EVIDENCE = INTRO+'장치 설치 증빙과 실도로 배출을 각각 검증하는 자료는 무엇인가요?'
CAPSS = CAPSS_CHOICE.format('2010년 10월~2014년')
ACTIVITY = '교체 차량 대당 연간 주행거리 18000km, 장치 차량 대당 연간 주행거리 18000km, 장치 실도로 PM10 저감률 60%.'


def ask(*texts, state=None, **options):
    for text in texts:
        state = respond(state,text,{'regions':REGIONS},today='2026-11-22',**options)
        assert state['route']=='bus_lifecycle'
    return state


def work(state):
    return state['result']['document']['work']


def test_published_budget_and_early_vehicle_counts_remain_separate():
    state = ask(COMPARE,EARLY)
    assert state['fields']['horizon']==48 and state['fields']['early_months']==24
    assert state['fields']['early_count']==2 and state['fields']['dpf_count']==3
    assert work(state)['arms']['dpf']['capital'] is None and work(state)['arms']['dpf']['direct'] is None
    assert [row['value'] for row in state['result']['metrics']]==[1,6_600_000]
    assert '3,300,000 × 2 = 6,600,000 원' in [row.expression for row in build(state['result'])[1]]
    impossible = ask('차령이 높은 네 대는 2년만 더 운영할 거예요.',state=state)
    assert impossible['fields']==state['fields'] and impossible['result']==state['result']


def test_crossing_and_change_only_the_requested_horizon():
    state = ask(COMPARE,EARLY,OPERATE_TO_END,RATES)
    assert [row['value'] for row in state['result']['metrics']]==[60,48,3_200_000,9_600_000]
    crossed = ask(CROSS,state=state)
    assert work(crossed)['switches'][0]['month']==32
    assert [row['value'] for row in crossed['result']['metrics']][:3]==[32,60,48]
    shortened = ask('기간을 3년으로 바꿔줘.',state=crossed)
    assert shortened['fields']['early_months']==24
    assert work(shortened)['arms']['dpf']['direct']==42
    assert work(shortened)['arms']['replace']['direct']==45
    assert work(shortened)['switches']==work(crossed)['switches']


def test_retirement_distinguishes_book_value_cash_and_recoupment():
    state = ask(COMPARE,EARLY,OPERATE_TO_END,RATES,RETIREMENT)
    assert state['pending_recheck']['keys']==['advance_scope']
    state = ask(ADVANCE_ALL,INSTALL,GRANT_TERMS,state=state)
    assert state['pending_recheck']['keys']==['grant_received'] and work(state)['grant'] is None
    state = ask(SUBSIDY,state=state)
    assert work(state)['book']=={'before':6_000_000,'after':15_000_000,'difference':9_000_000}
    assert work(state)['arms']['dpf']['capital']==18_000_000
    assert work(state)['grant']=={'rows':[[1,24,0],[2,0,70]],'amount':5_600_000}
    result = state['result']
    assert '1 × 4,000,000 × 0% + 2 × 4,000,000 × 70% = 5,600,000 원' in [row.expression for row in build(result)[1]]
    assert validate_result(json.loads(exports(result)['json']))==result


def test_official_3_month_recovery_bands_and_vehicle_factor_inputs():
    fields = dict(place='순천시',grant_terms=True,grant_received=1_000_000,dpf_count=1, dpf_km=18000,old_dpf=.5,dpf_eff=60,
                  replace_count=1,replace_km=18000,old_replace=.5,new_replace=.2,replace_months=36,horizon=36)
    for months in range(25):
        result = assess(dict(fields,dpf_months=months))
        expected = GRANT_RATES[months//3] if months<24 else 0
        assert result['grant']['amount']==10_000*expected
        assert result['rates']==pytest.approx({'replace':5.4,'dpf':5.4})
        assert not result['switches']


def test_evidence_and_wrong_region_do_not_invent_vehicle_values():
    state = ask(EVIDENCE)
    assert '입자 질량 측정' in state['result']['summary']
    assert '튜닝검사 결과' in state['result']['summary']
    assert state.get('pending_recheck') is None and work(state)['rates']=={'replace':None,'dpf':None}
    other = ask(EVIDENCE.replace('순천시','광양시'))
    assert not other['result']['metrics'] and not any('순천시' in source['title'] for source in other['result']['document']['source_snapshot']['sources'])
    held = ask(GRANT_TERMS,state=other)
    assert held['fields']==other['fields'] and '대상 지역을 순천시로' in held['clarification']['prompt']


def test_capss_fills_only_selected_exhaust_factors_and_keeps_missing_effectiveness():
    start = ask(COMPARE,EARLY,OPERATE_TO_END,CAPSS)
    assert start['pending_recheck']['keys']==['speed']
    assert to_question(checklist(start,REGIONS),{'electric':'confirmed'})==ELECTRIC
    with_factors = ask('평균차속 30km/h.',ELECTRIC,state=start)
    factor = .2125*30**-.465
    assert work(with_factors)['factors']==pytest.approx({'old_replace':factor,'old_dpf':factor,'new_replace':0})
    assert with_factors['pending_recheck']['keys']==['replace_km','dpf_km','dpf_eff']
    assert {spec.key:status for spec,_,status in checklist(with_factors,REGIONS)}['old_dpf']=='CAPSS 차종·실적용연식 대용값'
    final = ask(ACTIVITY,state=with_factors)
    assert final['pending_recheck']['keys']==['replace_maint','dpf_maint']
    assert work(final)['arms']['replace']['direct']==pytest.approx(4*18*factor)
    assert work(final)['arms']['dpf']['direct']==pytest.approx(8*18*factor*.6)
    proof = build(final['result'])[1]
    assert any('0.2125 × 30^(-0.465)' in row.expression for row in proof)


def test_provider_selects_only_verbatim_candidates_and_incomplete_output_holds_prior_result(monkeypatch):
    from clicomap.assistant import provider

    calls = []

    def select_all(_,payload,_schema,**_options):
        assert all(item['quote'] in payload['question'] for item in payload['source_inputs'])
        calls.append(payload)
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',select_all)
    start = ask(COMPARE,EARLY,use_llm=True,config=object())
    assert start['interpreter']=='compatible_llm' and len(calls)==2
    assert start['extraction']['applied_fields']=={'early_count':2,'early_months':24}
    monkeypatch.setattr(provider,'request_json',lambda *_args,**_kwargs:{'input_ids':[]})
    held = ask(OPERATE_TO_END,state=start,use_llm=True,config=object())
    assert held['fields']==start['fields'] and held['result']==start['result'] and held['extraction']['interpreter']=='llm_rejected'

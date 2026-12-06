from copy import deepcopy
from html import unescape
import json

import pytest

from clicomap.assistant import provider
from clicomap.assistant.carfree_question import CHOICE, CONFIRM
from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.planning.carfree import PILOT_SOURCE
from clicomap.reporting.calculation_record import build
from clicomap.reporting.carfree import summary_columns
from clicomap.reporting.model_implementation import method_for


INTRO = '서울 종로구입니다. 도심 두 구역 중 한 곳을 주말에 차 없는 거리로 운영합니다. '
SCHEDULE = INTRO+'행사일 하루 시범 시행과 토·일 이틀 운영의 예산과 효과를 비교해주세요.'
SUNDAY = '일요일은 오후 5시까지만 제한할 수 있어요.'
WEEKEND = '주말 공통 시간 10시~21시.'
BUDGET = '공통 1회 준비비 500만원, 시간당 통제비 50만원, 예산 상한 1,300만원.'
COUNT = '시간당 통제대상 통행량 300대.'
REVISE = '일요일만 16:00에 마감하는 걸로 바꿔줘.'
DISCOUNT = '시간당 통제비만 20% 낮춰줘.'
RESTORE = '직전 계산의 시간당 통제비 다시 써줘.'
BUS = INTRO+'도로 외곽으로 통행이 몰려 버스 속도가 느려지는 경우도 반영해주세요.'
BUS_INPUT = '버스 통제 전 거리 2km, 버스 통제 중 거리 3km, 버스 통제 전 속도 24km/h, 버스 통제 중 속도 15km/h.'
RUNS = '공통 버스 운행횟수 30회. NOx도 계산해줘.'
FACTORS = '버스 통제 전 NOx 계수 4g/km, 버스 통제 중 NOx 계수 5g/km.'
MONITOR = INTRO+'상가 앞 농도와 구 전체 측정소 농도가 다른 방향이면 결과를 어떻게 보나요?'
READINGS = '상가 앞 시행 전 35µg/m³, 상가 앞 시행 중 28µg/m³, 구 측정소 시행 전 22µg/m³, 구 측정소 시행 중 25µg/m³. PM2.5입니다.'
COVERAGE = INTRO+'정책 영향 범위에서 빠진 도로를 목록으로 보여주세요.'
ROADS = '두 구역 전체 도로: R1, R2, R3. 통제 도로: R1. 우회 도로: R2, R9.'
REGIONS = [{'code':'11110','name':'서울특별시 종로구'}, {'code':'11530','name':'서울특별시 구로구'}]


def ask(*texts,state=None,**options):
    for text in texts:
        state = respond(state,text,{'regions':REGIONS},today='2026-11-22',**options)
        assert state['route']=='carfree'
    return state


def work(state):
    result = validate_result(state['result'])
    return result['document']['work']


def test_public_pilot_hours_and_sunday_cap_flow_through_cost_traffic_and_trace():
    state = ask(SCHEDULE,SUNDAY)
    assert state['fields']['sun_cap']==17*60
    assert state['clarification']['choices']==[CHOICE]
    assert not work(state)['spending']
    full = ask(CHOICE,WEEKEND,BUDGET,COUNT,state=state)
    result = full['result']
    assert method_for(result)=='carfree'
    assert work(full)['hours']=={'pilot':11,'weekend':18}
    assert work(full)['spending']=={'pilot':10_500_000,'weekend':14_000_000}
    assert work(full)['counts']=={'pilot':3300,'weekend':5400}
    assert '시범안 예산 이내 · 주말안 예산 초과' in result['summary']
    assert '주말안 추가 통제대상 통행 2,100' in result['summary']
    assert PILOT_SOURCE['url'] in unescape(exports(result)['html'])
    assert validate_result(json.loads(exports(result)['json']))==result
    inputs,steps,output = summary_columns(result,build(result))
    assert any('10:00–21:00 (대학로 공지)' in row.expression for row in inputs)
    assert any('5,000,000 + 18 × 500,000 = 14,000,000 원'==row.expression for row in steps)
    assert '14,000,000 원' in [row.expression for row in output]
    assert any(spec.key=='pilot' and value=='10:00–21:00' and source.startswith('공개 참고값')
               for spec,value,source in checklist(full,REGIONS))
    changed = ask(REVISE,state=full)
    assert work(changed)['hours']=={'pilot':11,'weekend':17}
    assert work(changed)['spending']['weekend']==13_500_000
    assert work(changed)['counts']['weekend']==5100
    assert work(changed)['actual']['토요일']==11
    assert full['revision']<changed['revision']
    assert any(entry['result']==result for entry in changed['history'])


def test_pilot_reference_requires_correct_local_scope_date_and_choice():
    state = ask(SCHEDULE)
    wrong_date = ask('2026년 8월 30일 대학로 공지의 시범 통제 시간 사용',state=state)
    assert work(wrong_date)==work(state) and '2025년 8월 30일' in wrong_date['clarification']['prompt']
    ref = ask(CHOICE,state=state)
    cleared = ask('대학로 공지의 시범 통제 시간은 빼줘.',state=ref)
    assert not work(cleared)['reference'] and 'pilot' not in work(cleared)['hours']
    custom = ask('시범 운영 오후 1시~5시.',state=ref)
    assert work(custom)['hours']['pilot']==4 and not work(custom)['reference']
    moved = ask('서울 구로구',state=ref)
    assert moved['fields']['place']['code']=='11530' and not work(moved)['reference']
    assert CHOICE not in moved['clarification']['choices']
    assert 'pilot' not in work(ask(CHOICE,state=moved))['hours']


def test_relative_change_and_prior_record_only_change_the_selected_input():
    original = ask(SCHEDULE,SUNDAY,CHOICE,WEEKEND,BUDGET,COUNT)
    revised = ask(DISCOUNT,state=original)
    assert revised['fields']=={**original['fields'],'hour_cost':400_000}
    assert work(revised)['spending']=={'pilot':9_400_000,'weekend':12_200_000}
    assert revised['extraction']['contextual_edit']['before']==500_000
    restored = ask(RESTORE,state=revised)
    assert restored['fields']==original['fields'] and work(restored)==work(original)
    assert restored['extraction']['contextual_edit']['source_revision']==original['revision']


def test_no_bus_time_or_emissions_are_imputed_and_explicit_changes_recompute():
    state = ask(BUS,BUS_INPUT)
    assert work(state)==dict(time={'before':5,'after':12},delay=7)
    full = ask(RUNS,FACTORS,state=state)
    assert work(full)['delay_total']==3.5 and work(full)['nox_total']==0.21
    assert '7 × 30 ÷ 1,000 = 0.21 kg' in [row.expression for row in build(full['result'])[1]]
    original = deepcopy(full['result'])
    wrong = ask('버스 통제 중 속도 0km/h.',state=full)
    assert wrong['result']==original and '범위' in wrong['clarification']['prompt']
    changed = ask('버스 통제 중 속도 20km/h.',state=full)
    assert work(changed)['delay']==4 and work(changed)['nox_total']==0.21


def test_matched_observation_boundary_and_independent_signs():
    state = ask(MONITOR,READINGS)
    assert work(state)=={} and state['pending_recheck']['keys']==['paired']
    full = ask(CONFIRM,state=state)
    assert work(full)=={'shop':-7,'district':3}
    assert '반대 방향' in full['result']['summary']
    assert '28 − 35 = -7 µg/m³' in [row.expression for row in build(full['result'])[1]]
    different_time = ask('시간대가 달랐어요.',state=full)
    assert work(different_time)=={} and 'paired' in different_time['pending_recheck']['keys']
    switched = ask('PM10으로 다시 볼래요.',state=full)
    assert work(switched)=={} and 'shop_before' not in switched['fields']


def test_coverage_from_confirmed_same_scale_road_lists_and_structured_edit():
    initial = ask(COVERAGE)
    assert work(initial)=={}
    assert {'roads','closed'}==set(initial['pending_recheck']['keys'])
    state = ask(ROADS,state=initial)
    assert work(state)==dict(outside=['R2','R3'],covered=['R1'],reroute=['R2'],external=['R9'],detours_provided=True)
    assert '{R1, R2, R3} − {R1} → R2 · R3' in [row.expression for row in build(state['result'])[1]]
    previous = state['result']
    bad = ask('통제 도로: R4.',state=state)
    assert bad['result']==previous and '전체 목록에 없습니다' in bad['clarification']['prompt']
    question = to_question(checklist(state,REGIONS),{'closed':'R1, R2'})
    changed = ask(question,state=state)
    assert work(changed)['outside']==['R3'] and work(changed)['reroute']==['R2']


def test_provider_must_confirm_all_grounded_edits_before_mutation(monkeypatch):
    state = ask(SCHEDULE,SUNDAY,CHOICE,WEEKEND)
    calls = []

    def incomplete(prompt,payload,schema,**options):
        calls.append(payload)
        assert all(row['quote'] in BUDGET for row in payload['source_inputs'])
        return {'input_ids':[payload['source_inputs'][0]['id']]}

    monkeypatch.setattr(provider,'request_json',incomplete)
    config = provider.Connection('https://api.groq.com/openai/v1','test-key','test-model')
    rejected = ask(BUDGET,state=state,config=config,use_llm=True)
    assert len(calls)==2 and rejected['extraction']['interpreter']=='llm_rejected'
    assert rejected['result']==state['result'] and 'fixed' not in rejected['fields']

    def complete(prompt,payload,schema,**options):
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',complete)
    applied = ask(BUDGET,state=rejected,config=config,use_llm=True)
    assert applied['extraction']['interpreter']=='compatible_llm'
    assert work(applied)['spending']['weekend']==14_000_000

"""Test winter/summer trial schedules, electricity matching, and first-screen proof."""

import json

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.calculation_record import build
from clicomap.reporting.conversation import exports
from clicomap.reporting.furnace_trial import totals


REGIONS = [{'code':'43111','name':'충청북도 청주시 상당구'},{'code':'43112','name':'충청북도 청주시 서원구'}]
INTRO = '충북 청주시입니다. 유리공장 한 곳이 주말에만 전기로를 시험 가동합니다. '
COMPARE = INTRO+'기존 연료로 주말 가동하는 안과 전기로를 쓰는 안을 비교해주세요.'
BIWEEK = INTRO+'다음 해부터 주말 시험이 격주로 바뀌면 월별 결과가 어떻게 되나요?'
GUIDANCE = INTRO+'주말 전력배출계수에 어떤 날짜와 시간 자료를 써야 하는지 알려주세요.'
SUMMER = '부하가 높은 7~8월은 시험을 빼주세요.'
SCHEDULE = '평가연도 2027년, 토요일만 시험, 매주 시험.'
SCOPE = '전기로 시험만 제외'
FALLBACK = '시험하지 않는 날은 기존 연료로 가동'
SHARED = '전기로 시험일만 두 안의 공통 비교일로 사용'
DIRECT = 'NOx 기존 연료안 일당 굴뚝 배출량 3kg/일, 전기로 일당 굴뚝 배출량 0.3kg/일.'
UNIFORM = '전기로 가동일당 추가 전력량 1,000kWh/일, 소비단 NOx 전력 배출계수 0.2g/kWh.'
PROFILE = '소비단 시간대 대표 계수는 09시 0.1g/kWh, 10시 0.2g/kWh입니다.'
LOAD = '시험시간 09:30~11:30, 시험 중 평균 추가 소비전력 100kW.'
EVEN = '일 전력량을 시험시간에 균등 배분'


def ask(*questions,state=None,**options):
    for text in questions:
        state = respond(state,text,{'regions':REGIONS},today='2026-12-02',**options)
        assert state['route']=='furnace_trial'
        assert state['result']
    return state


def values(state):
    result = state['result']
    validate_result(json.loads(json.dumps(result,ensure_ascii=False)))
    work = result['document']['work']
    return work['months'],totals(work,state['fields'])


def test_summer_exclusions_keep_baseline_fuel_until_the_user_changes_the_scope():
    initial = ask(COMPARE,SUMMER,SCHEDULE)
    assert initial['fields']['excluded_months']==[7,8] and initial['fields']['year']==2027
    assert initial['pending_recheck']['keys']==['exclusion_scope']
    assert values(initial)==({},{})
    ready = ask(SCOPE,FALLBACK,DIRECT,UNIFORM,state=initial)
    months,annual = values(ready)
    assert annual==pytest.approx({'baseline':52,'trials':43,'fallback':9,'energy':43000,
                                 'baseline_direct':156,'alternative_direct':39.9,'grid':8.6,'difference':-107.5})
    assert months['07']['trials']==0 and months['07']['fallback']==5
    assert months['08']['trials']==0 and months['08']['fallback']==4
    assert '39.9 + 8.6 − 156 = -107.5 kg' in [row.expression for row in build(ready['result'])[1]]
    assert '전력거래소' in exports(ready['result'])['html']
    edited = ask('8월은 다시 포함해주세요.',state=ready)
    assert edited['fields']['excluded_months']==[7]
    assert values(edited)[1]['trials']==47
    replaced = ask('7월은 다시 포함하고 8월만 제외해주세요.',state=edited)
    assert replaced['fields']['excluded_months']==[8]
    assert values(replaced)[1]['trials']==48 and values(replaced)[1]['difference']==pytest.approx(-120)
    both = ask('두 안 모두 제외',state=ready)
    assert values(both)[1]['baseline']==43 and values(both)[1]['fallback']==0


def test_biweekly_first_date_and_reference_date_are_different_conditions():
    initial = ask(BIWEEK)
    assert initial['fields']['year']==2027 and initial['fields']['interval']==2
    first = ask('토·일 모두 시험, 첫 시험일 2027-01-16.',FALLBACK,state=initial)
    months,annual = values(first)
    assert months['01']['electric_dates']==['2027-01-16','2027-01-17','2027-01-30','2027-01-31']
    assert months['02']['electric_dates']==['2027-02-13','2027-02-14','2027-02-27','2027-02-28']
    assert (annual['baseline'],annual['trials'],annual['fallback'])==(104,50,54)
    reference = ask('격주 기준일 2027-01-16.',state=first)
    assert values(reference)[0]['01']['electric_dates'][:2]==['2027-01-02','2027-01-03']
    year = ask('2028년으로 바꿔줘.',state=first)
    assert year['pending_recheck']['keys']==['anchor']
    assert 'anchor' not in year['fields'] and year['fields']['off_action']=='fuel'


def test_partial_hours_weight_energy_and_missing_grid_values_do_not_become_zero():
    state = ask(COMPARE,SCHEDULE,DIRECT,LOAD,PROFILE)
    assert state['pending_recheck']['keys']==['uniform_load']
    assert values(state)[0]['01']['grid']['energy']==1000
    missing = ask(EVEN,state=state)
    months,annual = values(missing)
    assert 'grid' not in annual and 'difference' not in annual
    assert months['01']['grid']['matched']==10 and months['01']['grid']['total']==15
    assert months['01']['grid']['missing'][0]=='2027-01-02 11:00'
    assert '누락' in missing['result']['summary']
    full = ask('11시 0.3g/kWh입니다.',state=missing)
    months,annual = values(full)
    assert annual['energy']==10400 and annual['grid']==pytest.approx(2.08)
    assert months['01']['grid']['sample']=={'stamp':'2027-01-02 09:00','kwh':50,'factor':.1}
    assert months['01']['grid']['kg']==pytest.approx(.2)
    assert annual['alternative_direct']==pytest.approx(15.6) and annual['difference']==pytest.approx(-138.32)
    uneven = ask('전력은 시간대마다 달라요.',state=full)
    assert uneven['pending_recheck']['keys']==['uniform_load'] and 'grid' not in values(uneven)[1]


def test_actual_dates_match_only_the_selected_test_hour_and_carry_no_other_dates():
    base = ask(BIWEEK,'토요일만 시험, 첫 시험일 2027-12-25.',SHARED,DIRECT)
    data = ask('시험시간 09:00~10:00, 시험 중 평균 추가 소비전력 120kW.',
               '소비단 날짜·시간 계수 2027-12-18 09시 2.0g/kWh.',EVEN,state=base)
    assert values(data)[0]['12']['grid']['missing']==['2027-12-25 09:00']
    ready = ask('2027-12-25 09시 0.2g/kWh.',state=data)
    assert values(ready)[1]['grid']==pytest.approx(.024)
    assert values(ready)[1]['difference']==pytest.approx(-2.676)
    shifted = ask('시험시간 10:00~11:00으로 바꿔줘.',state=ready)
    assert values(shifted)[0]['12']['grid']['missing']==['2027-12-25 10:00']
    assert 'grid' not in values(shifted)[1]


def test_guide_and_structured_input_dont_treat_market_generation_as_emission_factor():
    guide = ask(GUIDANCE)
    assert not guide.get('clarification')
    assert 'MWh' in guide['result']['summary'] and len(guide['result']['document']['source_snapshot']['sources'])==3
    first = ask(COMPARE)
    form = to_question(checklist(first,REGIONS),{'year':2027,'weekdays':'토요일만 시험','interval':'매주 시험'})
    computed = ask(form,state=first)
    assert values(computed)[1]['trials']==52
    invalid = ask('발전단 NOx 전력 배출계수 0.2g/kWh입니다.',state=computed)
    assert invalid['fields']==computed['fields']
    assert '송배전 손실' in invalid['clarification']['prompt']

import json

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.calculation_record import build
from clicomap.reporting.conversation import exports
from clicomap.reporting.facility_ranking import CHOICES, SAME, SAME_INTENSITY, assess


QUESTION = '안산시에서 자료에 빈 날이 많은 공장과 자료가 충분한 공장을 한 순위로 비교해도 되나요?'
SCOPE = '2025년 PM10 자료입니다.'
RECORDS = ('A 공장 연간 가동 1,000시간, 유효 관측 100시간, 관측 배출량 100kg입니다. '
           'B 공장 연간 가동 1,000시간, 유효 관측 1,000시간, 관측 배출량 600kg입니다.')
UPPER = 'A 공장 미관측 배출률 상한 2kg/h입니다.'
UPDATED = 'A 공장 관측 배출량 700kg으로 바꿔줘.'
PRODUCTION = 'A 공장 연간 실제 생산량 2,000톤이고 B 공장 연간 실제 생산량 150톤입니다.'
REGIONS = [{'code':'41271','name':'경기도 안산시상록구'},{'code':'41273','name':'경기도 안산시단원구'}]


def ask(text,state=None,**kwargs):
    return respond(state,text,{'regions':REGIONS},today='2026-11-21',**kwargs)


def work(state):
    validate_result(json.loads(json.dumps(state['result'])))
    return state['result']['document']['work']


def ready():
    return ask(SAME,ask(RECORDS,ask(SCOPE,ask(CHOICES['mass'],ask(QUESTION)))))


def test_open_interval_overlap_and_stable_rank_from_observed_lower_bound():
    first = ask(QUESTION)
    assert first['route']=='facility_ranking' and first['fields']['place']['whole']
    assert first['clarification']['choices']==list(CHOICES.values())
    opening = ready()
    assert work(opening)['status']=='open' and work(opening)['sites']['a']['mass']==[100,None]
    overlap = ask(UPPER,opening)
    assert work(overlap)['status']=='overlap'
    assert work(overlap)['sites']['a']['mass']==[100,1900]
    assert any(row.expression=='공통 범위 600' for row in build(overlap['result'])[1])
    ranking = ask(UPDATED,overlap)
    assert work(ranking)['status']=='a' and work(ranking)['gap']==100
    assert any('A 공장 하한 700 > B 공장 상한 600' in row.expression for row in build(ranking['result'])[1])
    missing_upper = ask('A 공장 미관측 배출률 상한은 모르겠어요.',ranking)
    assert work(missing_upper)['sites']['a']['mass']==[700,None] and work(missing_upper)['status']=='a'
    assert not missing_upper.get('clarification')
    assert '10.1016/j.ijar.2004.10.006' in exports(ranking['result'])['html']


def test_switching_to_intensity_reconfirms_comparability_and_reverses_order():
    mass = ask(UPDATED,ask(UPPER,ready()))
    intensity = ask(CHOICES['intensity'],mass)
    assert intensity['pending_recheck']['keys']==['a_production','b_production']
    inputs = ask(PRODUCTION,intensity)
    assert work(inputs)['status']=='pending' and inputs['clarification']['choices']==[SAME_INTENSITY]
    confirmed = ask('네, 맞아요.',inputs)
    assert work(confirmed)['status']=='b' and work(confirmed)['gap']==2.75
    assert work(confirmed)['sites']['a']['score']==[.35,1.25]
    assert [row.expression for row in build(confirmed['result'])[2]]==['B 공장','0.35 ~ 1.25 kg/생산톤','4 kg/생산톤']


def test_public_annual_mass_has_normalized_units_and_cannot_mix_periods():
    scoped = ask('2025년 총먼지입니다.',ask(CHOICES['mass'],ask(QUESTION)))
    state = ask('A 공장 공표 연간 총배출량 1.2톤, B 공장 공표 연간 총배출량 750kg입니다.',scoped)
    assert all(row['coverage'] is None for row in work(state)['sites'].values())
    compared = ask(SAME,state)
    assert work(compared)['status']=='a' and work(compared)['gap']==450
    assert work(compared)['sites']['a']['origin'].startswith('사용자 입력 공표값')
    invalid = ask('A 공장 2024년 공표 연간 배출량 1200kg, B 공장 2025년 공표 연간 배출량 750kg.',compared)
    assert invalid['result']==compared['result'] and '공통 기준연도' in invalid['clarification']['prompt']
    reset = ask('기준연도를 2024년으로 바꿔줘.',compared)
    assert reset['fields']['year']==2024 and 'a_annual' not in reset['fields']
    forecast='안산 단원구 내일 PM2.5 농도를 알려줘.'
    assert ask(forecast,compared)['route']==ask(forecast)['route']!='facility_ranking'


def test_zero_bounds_and_touching_intervals_and_checklist():
    initial = ready()
    rows = checklist(initial,REGIONS)
    form = to_question(rows,dict(a_bounds='0~2kg/h'))
    assert work(ask(form,initial))['status']=='overlap'
    fields = dict(basis='mass',pollutant='PM10',year=2025,matched=SAME,
                  a_total=1000,a_observed=100,a_mass=100,a_bounds=[0,1],b_annual=1000)
    assert assess(fields)['status']=='overlap'
    assert assess({**fields,'a_annual':1000})['status']=='tie'
    with pytest.raises(ValueError):
        assess({**fields,'a_total':8784})
    with pytest.raises(ValueError):
        assess({**fields,'a_annual':90})

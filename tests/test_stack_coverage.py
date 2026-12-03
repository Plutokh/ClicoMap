import json

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.calculation_record import build
from clicomap.reporting.conversation import exports
from clicomap.reporting.stack_coverage import REPRESENTATIVE, SAME, assess


QUESTION = '포항시에서 굴뚝 먼지 측정 횟수가 분기당 한 번이면 1년 감축량을 어느 정도까지 믿어도 되나요?'
HOURS = ('교체 전 연간 가동 6,000시간, 유효 관측 4시간, 관측 배출량 12kg입니다. '
         '교체 후 연간 가동 6,000시간, 유효 관측 4시간, 관측 평균 배출률 2kg/h입니다.')
BOUNDS = '교체 전 미관측 배출률은 2~4kg/h, 교체 후 미관측 배출률은 1~3kg/h입니다.'
TIGHTER = '교체 후 미관측 배출률을 1~1.5kg/h로 바꿔줘.'
REGIONS = [{'code':'47111','name':'경상북도 포항시남구'}, {'code':'47113','name':'경상북도 포항시북구'}]


def ask(text,state=None,**kwargs):
    return respond(state,text,{'regions':REGIONS},today='2026-11-21',**kwargs)


def work(state):
    validate_result(json.loads(json.dumps(state['result'])))
    return state['result']['document']['work']


def coverage_ready():
    return ask(SAME,ask(HOURS,ask(QUESTION)))


def test_four_planned_samples_are_distinct_from_hours_and_signed_bounds():
    start = ask(QUESTION)
    assert start['route']=='stack_coverage' and start['fields']['place']['whole']
    assert start['result']['metrics'][0]['value']==4 and work(start)['difference'] is None
    assert any('4분기' in row.expression for row in build(start['result'])[1])
    records = ask(HOURS,start)
    assert records['clarification']['choices']==[SAME]
    assert work(records)['periods']['after']['covered']==8
    assert work(records)['periods']['after']['coverage']==pytest.approx(4/6000*100)
    complete = ask(BOUNDS,ask(SAME,records))
    assert work(complete)['difference']==[-5992,17992]
    assert '감축 방향이 확정되지' in complete['result']['summary']
    revised = ask(TIGHTER,complete)
    assert work(revised)['difference']==[3002,17992]
    assert any('12,004 − 9,002' in row.expression for row in build(revised['result'])[1])
    assert any(row.expression=='3,002 ~ 17,992 kg/년' for row in build(revised['result'])[2])
    assert 'keco.or.kr' in exports(revised['result'])['html']


def test_extrapolation_is_separate_and_observed_only_clears_assumed_bounds():
    ready = coverage_ready()
    assert ready['clarification']['choices']==[REPRESENTATIVE]
    estimated = ask(REPRESENTATIVE,ready)
    assert work(estimated)['extrapolation']==6000 and work(estimated)['difference'] is None
    compared = ask(BOUNDS,estimated)
    actual = ask('관측 구간만 볼게요.',compared)
    assert work(actual)['difference'] is None and work(actual)['extrapolation'] is None
    assert {row['value'] for row in actual['result']['metrics'] if row['unit']=='kg'}=={8,12}
    assert not actual.get('clarification')
    assert not {'before_bounds','after_bounds'}&actual['fields'].keys()


def test_unit_enforcement_scope_changes_and_fully_observed_records():
    ready = coverage_ready()
    invalid = ask('교체 후 유효 관측시간 7,000시간으로 바꿔줘.',ready)
    assert invalid['result']==ready['result'] and '넘을 수 없습니다' in invalid['clarification']['prompt']
    invalid = ask('교체 후 관측 배출량 20mg/m³입니다.',ready)
    assert invalid['result']==ready['result']
    selected = ask('PM10으로 바꿔줘.',ready)
    assert selected['fields']['pollutant']=='PM10' and 'after_rate' not in selected['fields']
    forecast = '포항 북구 내일 PM2.5 농도를 알려줘.'
    assert ask(forecast,ready)['route']==ask(forecast)['route']!='stack_coverage'
    fields = dict(pollutant='TSP',matched=True,before_total=10,before_observed=10,before_rate=.1,
                  after_total=10,after_observed=10,after_mass=1)
    assert assess(fields)['difference']==[0,0]
    with pytest.raises(ValueError):
        assess({**fields,'before_observed':0})
    form = to_question(checklist(ready,REGIONS),dict(before_bounds='2~4kg/h',after_bounds='1~3kg/h'))
    assert work(ask(form,ready))['difference']==[-5992,17992]

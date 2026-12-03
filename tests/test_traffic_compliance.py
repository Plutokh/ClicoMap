import json
from html import escape

import pandas as pd
import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.calculation_record import build
from clicomap.reporting.conversation import exports
from clicomap.reporting.traffic_compliance import PLATES_URL, SCHEMES, inventory_reference


QUESTION = '대구 서구에서 차량 규제 준수율이 40%일 때와 80%일 때 예산은 같은데 효과가 얼마나 달라요?'
COMMON = '대상 비중 60%, 면제율 20%, 순주행 감소율 75%로 적용해줘.'
SCHEDULE = '2026-11-20부터 4일 동안 평일만 시행'
REGIONS = [{'code':'27170','name':'대구광역시 서구'}, {'code':'27290','name':'대구광역시 달서구'}]
SOURCES = {'regions':REGIONS,'capss':pd.DataFrame([
    dict(sgg_code='27170',year=2022,sector='도로이동오염원',nox_tpy=730),
    dict(sgg_code='27170',year=2023,sector='도로이동오염원',nox_tpy=365,pm25_tpy=3.65,sox_tpy=0),
    dict(sgg_code='27170',year=2023,sector='비산먼지',nox_tpy=500),
    dict(sgg_code='27290',year=2023,sector='도로이동오염원',nox_tpy=100),
])}


def ask(text, state=None, *, resources=SOURCES, **kwargs):
    return respond(state,text,resources,today='2026-11-21',**kwargs)


def work(state):
    validate_result(json.loads(json.dumps(state['result'])))
    return state['result']['document']['work']


def ready(**kwargs):
    state = ask(QUESTION,**kwargs)
    state = ask(SCHEMES['plate'],state,**kwargs)
    state = ask(COMMON,state,**kwargs)
    return ask(SCHEDULE,state,**kwargs)


def test_public_reference_keeps_inventory_and_policy_assumptions_separate():
    initial = ask(QUESTION)
    assert initial['fields']['rates']==[40,80]
    assert initial['pending_recheck']['keys']==['scheme']
    options = ask(SCHEMES['plate'],initial)
    assert work(options)['restricted']==50
    rows = {spec.key:(value,status) for spec,value,status in checklist(options,REGIONS)}
    assert rows['restricted']==(50,'공개 제도 설계 · 2부제 번호판 몫')
    assert rows['year']==(2023,'CAPSS 공표값 · 선택 지역에서 보유한 최신 연도')
    assert rows['traffic_coverage_pct'][0] is None

    state = ready()
    value = work(state)
    assert value['activities']==pytest.approx([7.2,14.4])
    assert value['schedule']['active_dates']==['2026-11-20','2026-11-23']
    assert value['delta']==pytest.approx(144)
    series = {row['species']:row for row in value['rows']}
    assert len(series)==9 and series['NOx']['reduced']==pytest.approx([144,288])
    assert series['PM2.5']['reduced']==pytest.approx([1.44,2.88])
    assert series['SOx']['reduced']==[0,0] and series['PM10']['reduced']==[None,None]
    inputs,equations,outputs = build(state['result'])
    assert 'NOx 365t/년' in inputs[1].expression
    assert '2/365' in equations[-1].expression
    assert outputs[0].expression=='144 kg'
    assert f'href="{escape(PLATES_URL)}"' in exports(state['result'])['html']


def test_edits_distinguish_budget_region_period_and_capss_year():
    baseline = ready()
    capped = ask('공통 예산 2천만원',baseline)
    assert '실제 지출은 확인' in capped['result']['summary']
    assert 'spend' not in capped['fields']
    priced = ask('공통 지출 가정 2천5백만원',capped)
    assert '초과합니다' in priced['result']['summary'] and work(priced)['delta']==work(capped)['delta']
    edited = ask('준수율은 30퍼센트와 90퍼센트로 바꿔줘.',priced)
    assert work(edited)['delta']==pytest.approx(216)
    assert edited['fields']['budget']==20_000_000 and edited['fields']['spend']==25_000_000
    older = ask('시작일 2022-01-03',edited)
    assert work(older)['year']==2022 and work(older)['delta']==pytest.approx(864)
    requested = ask('CAPSS 기준 2025년으로 바꿔줘',edited)
    assert (requested['pending_recheck']['keys'],work(requested)['delta'])==(['year'],None)
    changed = ask('대구 달서구로 바꿔줘',edited)
    assert changed['fields']['region']=='27290' and changed['fields']['rates']==[30,90]
    assert 'traffic_coverage_pct' not in changed['fields'] and work(changed)['delta'] is None


def test_unsupported_schedule_and_unrelated_questions_do_not_silently_edit():
    baseline = ready()
    guarded = ask('매일 시행하되 공휴일은 빼줘.',baseline)
    assert work(guarded)['schedule'] is None and guarded['pending_recheck']['keys']==['traffic_week']
    fixed = ask('매일 시행',guarded)
    assert work(fixed)['delta']==pytest.approx(288)
    invalid = ask('시행기간은 2.5일 동안으로 해줘.',baseline)
    assert invalid['result']==baseline['result'] and '정수' in invalid['clarification']['prompt']
    q = '대구 서구 내일 PM2.5 농도를 보여줘.'
    assert ask(q,baseline)['route']==ask(q)['route']!='traffic_compliance'


@pytest.mark.parametrize('message',[
    '시행 시작일은 2026-11-24. 배출 자료 관측일은 2026-11-19이고 정책 시행기간은 5일이에요.',
    '2026-11-19는 관측일입니다. 정책 시행기간은 5일이고 시작일은 2026년 11월 24일입니다.',
    '시행 시작일은 2026-11-20 말고 2026-11-24로요. 시행기간은 5일입니다. 연간 실제 운행한 날은 220일입니다.',
])
def test_schedule_keeps_observation_date_and_annual_activity_out_of_policy_fields(message,monkeypatch):
    from clicomap.assistant import provider

    calls=[]
    def confirm(_instructions,payload,_schema,**_options):
        calls.append(payload)
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',confirm)
    baseline=ready()
    answer=ask(message,baseline,use_llm=True,config=object())
    assert answer['interpreter']=='compatible_llm' and not answer.get('clarification')
    assert answer['extraction']['applied_fields']=={'start':'2026-11-24','days':5}
    assert answer['fields']=={**baseline['fields'],'start':'2026-11-24','days':5}
    assert len(calls)==1 and {row['key']:row['value'] for row in calls[0]['source_inputs']}==answer['extraction']['applied_fields']
    assert len(work(answer)['schedule']['active_dates'])==4 and work(answer)['delta']==pytest.approx(288)


def test_observation_only_is_read_only_and_partial_start_retains_clear_period():
    baseline=ready()
    read=ask('배출 원자료 관측일은 2026-11-25입니다. 시행 시작일은 그대로요.',baseline)
    assert read['fields']==baseline['fields'] and read['result']==baseline['result']
    assert read['extraction']['read_only'] and not read['clarification']
    partial=ask('시행 시작일 2026년 12월이고 정책 기간은 5일입니다.',baseline)
    assert 'start' not in partial['fields'] and partial['fields']['days']==5
    assert partial['pending_recheck']['keys']==['start'] and '연·월·일' in partial['clarification']['prompt']
    assert work(partial)['schedule'] is None and work(partial)['delta'] is None
    final=ask('2026년 12월 7일입니다.',partial)
    assert final['fields']['days']==5 and final['fields']['start']=='2026-12-07'
    assert work(final)['delta']==pytest.approx(360) and not final['clarification']


def test_joint_source_wins_and_missing_year_is_not_replaced_with_another_region():
    joint = dict(version={'year':2023,'source_url':'https://air.go.kr/file/download.do?fileId=887'},
                 inventory=pd.DataFrame([dict(sgg_code='27170',year=2023,sector='도로이동오염원',nox_tpy=100)]))
    resources = dict(SOURCES,joint=joint)
    assert work(ready(resources=resources))['delta']==pytest.approx(100*2/365*.072*1000)
    assert inventory_reference(resources,'27170')['version']==joint['version']
    assert inventory_reference(resources,'27171')['baseline']==[]
    assert inventory_reference(resources,'27170',as_of_year=2021)['baseline']==[]


def test_checklist_submits_custom_and_calendar_conditions():
    initial = ask(SCHEMES['custom'],ask(QUESTION))
    fields = dict(restricted=25,traffic_coverage_pct=60,traffic_exempt_pct=20,traffic_response_pct=75)
    submitted = ask(to_question(checklist(initial,REGIONS),fields),initial)
    assert work(submitted)['activities']==pytest.approx([3.6,7.2])
    period = to_question(checklist(submitted,REGIONS),dict(start='2023-12-29',days=4,traffic_week='weekdays'))
    state = ask(period,submitted)
    assert work(state)['calendar']=={'365':1,'366':1}
    assert work(state)['delta']==pytest.approx(365*(1/365+1/366)*.036*1000)

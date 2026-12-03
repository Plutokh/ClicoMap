from copy import deepcopy

import pytest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.planning.flood_cleanup import MATCHED
from clicomap.reporting.calculation_record import build
from clicomap.reporting.model_implementation import method_for


REGIONS=[{'name':'부산광역시 사상구','code':'26530'},{'name':'부산광역시 사하구','code':'26380'}]
INTRO='부산 사상구입니다. 공단 앞 도로가 침수된 뒤 일주일 동안 먼지가 늘었습니다. '
COST=INTRO+'긴급 청소를 3일 하는 안과 7일 하는 안의 소요비용을 보여주세요.'
CLOCK='청소가 시작된 날의 측정기 시각이 오전 11시예요.'
FEES='하루 작업비 70만원, 공통 1회 출동비 35만원.'
START='첫날 실제 청소 시작 시각은 오전 10시 30분입니다.'
COLLECTION=INTRO+'수거량이 첫날에 몰리면 일수를 늘려도 효과가 비례할까요?'
PLAN='수거량 관측 예정일 7일. 3일 하는 안과 7일 하는 안도 비교해주세요.'
FIRST='1일차 수거량 480kg, 2일차 수거량 120kg, 3일차 수거량 60kg.'
REST='4일차 수거량 40kg, 5일차 수거량 20kg, 6일차 수거량 10kg, 7일차 수거량 5kg.'
WEEKLY=INTRO+'결측일이 포함된 주평균을 표시할 때 유효 일수도 같이 보여주세요.'
DAILY=('주간 집계 시작일 2026-07-13. 2026-07-13 PM10 42µg/m³, 유효시간 24시간. '
       '2026-07-14 PM10 0µg/m³, 유효시간 20시간. 2026-07-15 PM10 50µg/m³, 유효시간 17시간. '
       '2026-07-17 PM10 30µg/m³, 유효시간 18시간.')
ADJUST=INTRO+'강수와 통행량 변화를 감안해서 청소 전후 농도 차이를 판단하려면 어떻게 해야 하나요?'
PMS=('청소구간 전 PM10 72µg/m³, 청소구간 후 PM10 43µg/m³. '
     '대조구간 전 PM10 60µg/m³, 대조구간 후 PM10 48µg/m³.')
TRAFFIC=('청소구간 전 교통량 1,000대, 청소구간 후 교통량 950대. '
         '대조구간 전 교통량 800대, 대조구간 후 교통량 820대.')
RAIN='청소 전 강수량 0mm, 청소 후 강수량 0.2mm. 강수 허용 상한 1mm, 교통량 변화 허용률 10%.'


def ask(text,state=None,**kwargs):
    return respond(state,text,{'regions':REGIONS},today='2026-11-22',**kwargs)


def work(state):
    return validate_result(state['result'])['document']['work']


def test_separate_cost_plans_and_first_day_clock_preserve_original_fields():
    initial=ask(COST)
    assert initial['fields']['short']==3 and initial['fields']['long']==7
    assert initial['pending_recheck']['keys']==['day_cost']
    observed=ask(CLOCK,initial)
    assert observed['fields']['reading_min']==660 and 'work_min' not in observed['fields']
    assert work(observed)=={'extra_days':4}
    costs=ask(FEES,observed)
    assert work(costs)['totals']=={'short':2450000,'long':5250000}
    assert work(costs)['extra_cost']==2800000
    ready=ask(START,costs)
    assert work(ready)['time_difference']==30
    assert method_for(ready['result'])=='flood_cleanup'
    assert '(7 − 3) × 700,000 = 2,800,000 원' in exports(ready['result'])['html']
    equal=ask('실제 청소 시작 시각 11:00.',ready)
    assert work(equal)['time_difference']==0 and '전후 미분류' in equal['result']['metrics'][-1]['basis']


def test_collection_needs_coverage_and_only_measures_observed_mass():
    plan=ask(PLAN,ask(COLLECTION))
    assert plan['fields']['collection_days']==7
    partial=ask(FIRST,plan)
    assert work(partial)['known']==660 and work(partial)['count']==3
    assert 'first_share' not in work(partial)
    ready=ask(REST,partial)
    assert work(ready)['total']==735 and work(ready)['first_share']==pytest.approx(100*480/735)
    assert work(ready)['additional']==75
    assert '735 − 660 = 75 kg' in [item.expression for item in build(ready['result'])[1]]
    changed=ask('4일차 결측으로 바꿔주세요.',ready)
    assert work(changed)['known']==695 and work(changed)['count']==6 and 'additional' not in work(changed)


def test_weekly_uses_valid_days_with_known_zero_and_distinct_missing_states():
    ready=ask(DAILY,ask(WEEKLY))
    assert ready['fields']['week_start']=='2026-07-13'
    assert work(ready)['mean']==24 and work(ready)['used']=={'1':42,'2':0,'5':30}
    assert work(ready)['dropped']['3']=='유효시간 부족' and work(ready)['dropped']['4']=='기록 없음'
    assert '(42 + 0 + 30) ÷ 3 ≈ 24 µg/m³' in build(ready['result'])[1][0].expression
    rows=checklist(ready,REGIONS)
    revised=ask(to_question(rows,{'daily.3.hours':18}),ready)
    assert work(revised)['mean']==30.5 and work(revised)['days']==4
    moved=ask('주간 집계 시작일 2026-07-20.',ready)
    assert work(moved)['days']==0 and 'daily' not in moved['fields']
    outside=ask('2026-07-22 PM10 30µg/m³, 유효시간 18시간.',ready)
    assert outside['result']==ready['result'] and '1~7일차' in outside['clarification']['prompt']


def test_adjustment_requires_confirmed_matching_and_checks_both_traffic_series():
    waiting=ask(PMS+' '+TRAFFIC+' '+RAIN,ask(ADJUST))
    assert work(waiting)=={'treated':29,'control':12} and waiting['pending_recheck']['keys']==['matched']
    ready=ask(MATCHED,waiting)
    assert work(ready)['adjusted']==17
    assert work(ready)['traffic_changes']=={'treated':-5,'control':2.5}
    held=ask('교통량 변화 허용률 3%.',ready)
    assert work(held)['traffic_ok'] is False and 'adjusted' not in work(held)
    retimed=ask('청소구간 전 PM10 75µg/m³.',ready)
    assert retimed['pending_recheck']['keys']==['matched'] and 'adjusted' not in work(retimed)
    tampered=deepcopy(ready['result'])
    tampered['metrics'][0]['value']=17.1
    with pytest.raises(ValueError,match='일치하지'):
        validate_result(tampered)


def test_switch_between_cost_and_collection_preserves_same_incident_inputs():
    pricing=ask(FEES,ask(COST))
    collection=ask('일별 수거량도 알려줘.',pricing)
    assert collection['fields']['mode']=='collection' and collection['fields']['short']==3
    restored=ask('비용을 다시 보여줘.',ask(PLAN,collection))
    assert restored['fields']['mode']=='cost' and work(restored)['extra_cost']==2800000
    moved=ask('부산 사하구',restored)
    assert moved['fields']['place']['code']=='26380' and 'flood_modes' not in moved['fields']

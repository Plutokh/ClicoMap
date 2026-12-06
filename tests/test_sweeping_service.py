from copy import deepcopy

import pytest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.calculation_record import build
from clicomap.reporting.model_implementation import method_for
from clicomap.reporting.sweeping_service import PM10_DIFFERENCE, summary_columns


REGIONS = [{'code':'45111','name':'전북특별자치도 전주시 완산구'},
           {'code':'45113','name':'전북특별자치도 전주시 덕진구'},
           {'code':'45130','name':'전북특별자치도 군산시'}]
INTRO = '전북 전주시입니다. 노면 청소 장비 4대가 상업가로와 학교 주변을 나눠 다닙니다. '
ROUTES = INTRO+'같은 하루 주행거리로 학교 주변에 한 번 더 들어가는 안과 상업가로를 더 청소하는 안을 비교해주세요.'
ANNUAL = INTRO+'현장 휴무 때문에 평일 5일 대신 3일만 운행하면 연간 비용이 얼마나 줄어요?'
MONITOR = INTRO+'수거한 먼지량으로 공기 중 재비산 감소량을 검증할 수 있나요?'
GEOMETRY = INTRO+'같은 구간을 왕복했을 때 청소거리와 적용 면적을 구분해주세요.'
RUSH = '아침 출근 시간에는 운행할 수 없습니다.'
DISTANCES = ('하루 차량군 총 주행거리 80km. 학교안 학교 청소거리 24km, 학교안 상업가로 청소거리 36km, 학교안 공차 거리 20km. '
             '상업안 학교 청소거리 16km, 상업안 상업가로 청소거리 44km, 상업안 공차 거리 20km.')
RATES = '학교 PM10 감축계수 200g/km. 상업가로 PM10 감축계수 100g/km.'
HOURS = '운행 금지 시간 07:00~09:00. 학교안 운행 시간 08:30~11:00. 상업안 운행 시간 09:00~12:00.'
SHIFT = '학교안 운행 시간 09:30~12:00.'
COSTS = '연간 실제 운행주 48주. 차량군 하루 변동비 40만원.'
PROBES = '전 타이어 좌우 평균 92µg/m³, 전 배경 PM10 42µg/m³, 후 타이어 좌우 평균 65µg/m³, 후 배경 PM10 38µg/m³.'
CHANNELS = ('전 왼쪽 타이어 PM10 90µg/m³, 전 오른쪽 타이어 PM10 94µg/m³, 전 배경 PM10 42µg/m³. '
            '후 왼쪽 타이어 PM10 60µg/m³, 후 오른쪽 타이어 PM10 70µg/m³, 후 배경 PM10 38µg/m³.')
COLLECTION = '현장 수거량 50kg. 접수 기록의 실제 청소거리 10km.'
STRIP = '같은 구간 편도 길이 2km, 왕복 1회, 양방향 모두 청소. 한 번 청소 폭 3m. 같은 띠를 반복 청소.'


def ask(text,state=None,**options):
    return respond(state,text,{'regions':REGIONS},today='2026-11-22',**options)


def work(state):
    return validate_result(state['result'])['document']['work']


def test_distance_balance_and_hours_gate_the_direct_pm10_comparison():
    initial = ask(ROUTES)
    assert initial['fields']['place']['name'].endswith('전주시')
    assert initial['fields']['vehicles']==4
    assert initial['pending_recheck']['keys']==['total_km']
    aligned = ask(DISTANCES,ask(RUSH,initial))
    assert aligned['pending_recheck']['keys']==['blocked_window']
    assert work(aligned)['totals']==dict(school=80,market=80)
    assert work(aligned)['gains']==dict(school=8,market=-8)
    blocked = ask(RATES,ask(HOURS,aligned))
    assert work(blocked)['overlaps']==dict(school=30,market=0) and 'pm10' not in work(blocked)
    blocked_preview = summary_columns(blocked['result'],build(blocked['result']))
    assert blocked_preview[2][0].label==PM10_DIFFERENCE
    assert blocked_preview[2][0].expression.startswith('산정 보류 · 금지시간')
    ready = ask(SHIFT,blocked)
    assert work(ready)['overlaps']==dict(school=0,market=0)
    assert work(ready)['pm10']==pytest.approx(.8)
    applied,equations,values = summary_columns(ready['result'],build(ready['result']))
    assert [row.label for row in applied]==[row.label for row in equations]==[row.label for row in values]
    assert '학교 0.2 kg/km / 상업 0.1 kg/km' in applied[0].expression
    assert equations[0].expression=='(8) × 0.2 + (-8) × 0.1 = 0.8 kg/일'
    assert values[0].expression=='0.8 kg/일'
    assert method_for(ready['result'])=='sweeping_service'
    assert '24 + 36 + 20 = 80 km' in exports(ready['result'])['html']
    inconsistent = ask('상업안 공차 거리 15km.',ready)
    assert work(inconsistent)['reconciled']['market'] is False and 'gains' not in work(inconsistent)
    assert inconsistent['pending_recheck']['keys']==['market_school','market_market','market_move']
    new_region = ask('전북 군산시',ready)
    assert 'total_km' not in new_region['fields'] and new_region['fields']['place']['code']=='45130'


def test_annual_review_uses_actual_weeks_and_only_variable_savings():
    initial = ask(ANNUAL)
    assert work(initial)=={} and initial['pending_recheck']['keys']==['weeks']
    ready = ask(COSTS,initial)
    assert work(ready)==dict(before=240,after=144,saved=38_400_000,before_variable=96_000_000,after_variable=57_600_000)
    changed = ask('연간 공통 고정비 2천만원.',ready)
    assert work(changed)['before_total']==116_000_000 and work(changed)['after_total']==77_600_000
    assert work(changed)['saved']==38_400_000
    assert '(240 − 144) × 400,000 = 38,400,000 원' in build(changed['result'])[1][0].expression
    question = to_question(checklist(changed,REGIONS),{'after_days':4})
    assert work(ask(question,changed))['saved']==19_200_000
    invalid = ask('연간 실제 운행주 56주.',changed)
    assert invalid['result']==changed['result']
    assert '연간 실제 운행주' in invalid['clarification']['prompt']


def test_annual_short_edits_use_the_current_fleet_and_the_revised_schedule_only():
    current = ask(COSTS,ask(ANNUAL))
    days = ask('바뀐 건 주 4일이면 어떻게 돼?',current)
    assert (days['fields']['before_days'],days['fields']['after_days']) == (5,4)
    assert work(days)['saved'] == 19_200_000
    cost = ask('하루에 50만원이 들면 어떻게 돼?',days)
    assert cost['fields'] == {**days['fields'],'day_cost':500_000}
    assert work(cost)['saved'] == 24_000_000
    assert '(240 − 192) × 500,000 = 24,000,000 원' == build(cost['result'])[1][0].expression


def test_annual_schedule_edits_leave_the_prior_schedule_and_cost_in_place():
    current = ask(COSTS,ask(ANNUAL))
    for wording in ('바뀐 운행 일정은 주 4일이에요.', '변경 일정만 주 4일로 바꿔줘.'):
        revised = ask(wording,current)
        assert revised['fields']=={**current['fields'],'after_days':4}
        assert work(revised)['saved']==19_200_000
        assert work(ask('차량군 하루 변동비는 55만원으로 바꿔줘.',revised))['saved']==26_400_000


def test_annual_fixed_cost_requires_an_annual_input():
    current = ask(COSTS,ask(ANNUAL))
    for wording in ('월 공통 고정비 2천만원.', '연간 공통 고정비 2천만원/일.'):
        assert 'fixed' not in ask(wording,current)['fields']
    explicit = ask('공통 고정비가 연 2천만원 있어요.',current)
    assert explicit['fields']['fixed'] == 20_000_000
    assert work(explicit)['saved'] == 38_400_000


def test_road_collection_and_matched_moving_pm10_use_different_measures():
    collected = ask(COLLECTION,ask(MONITOR))
    assert work(collected)=={'yield_kg_km':5,'tire_means':{}}
    pending = ask(PROBES,collected)
    assert pending['pending_recheck']['keys']==['matched'] and 'contrast' not in work(pending)
    assert 'contrast' not in work(ask('아니요',pending))
    ready = ask('네',pending)
    assert work(ready)==dict(yield_kg_km=5,tire_means={'before':92,'after':65},before_pm10=50,after_pm10=27,contrast=23)
    assert '23 µg/m³' in build(ready['result'])[2][0].expression
    changed = ask('후 타이어 좌우 평균 95µg/m³.',ready)
    assert 'contrast' not in work(changed)
    assert work(ask('네',changed))['contrast']==-7


def test_missing_tire_averages_are_derived_from_supplied_channels():
    pending = ask(CHANNELS,ask(MONITOR))
    assert pending['pending_recheck']['keys']==['matched']
    ready = ask('네',pending)
    assert work(ready)['contrast']==23
    rows = {field.key:(value,status) for field,value,status in checklist(ready,REGIONS)}
    assert rows['before_tire']==(92,'공개 한국환경공단 측정식으로 계산')
    assert '(90 + 94) ÷ 2 = 92 µg/m³' in [item.expression for item in build(ready['result'])[1]]
    corrected = ask('전 왼쪽 타이어 PM10 94µg/m³.',ready)
    assert work(corrected)['tire_means']['before']==94 and 'contrast' not in work(corrected)
    assert work(ask('네',corrected))['contrast']==25


def test_roundtrip_distinguishes_driving_passes_and_unique_coverage():
    initial = ask(GEOMETRY)
    assert initial['pending_recheck']['keys']==['segment']
    repeated = ask(STRIP,initial)
    assert work(repeated)==dict(drive_km=4,clean_km=4,pass_area=12000,unique_area=6000,applied_width=3)
    assert '2 × 1,000 × 3 = 6,000 m²' in [r.expression for r in build(repeated['result'])[1]]
    expanded = ask('서로 겹치지 않는 띠 청소',repeated)
    assert work(expanded)['unique_area']==12_000
    overlap = ask('중복 제거 실제 청소 폭 4.5m.',expanded)
    assert work(overlap)['unique_area']==9_000
    held = ask('실제 청소 통과 3회.',overlap)
    assert held['result']==overlap['result']
    half = ask('한쪽만 청소. 한 번 청소 폭 3m.',expanded)
    assert work(half)['clean_km']==2 and work(half)['drive_km']==4
    changed = deepcopy(expanded['result'])
    changed['metrics'][0]['value']=2
    with pytest.raises(ValueError,match='일치하지'):
        validate_result(changed)

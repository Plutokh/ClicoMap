from copy import deepcopy

import pytest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.planning.sweeping_trial import SOURCES, WATER_CHOICE, WATER_PRICE_CHOICE
from clicomap.reporting.calculation_record import build
from clicomap.reporting.model_implementation import method_for


REGIONS = [{'code':'11260','name':'서울특별시 중랑구'},{'code':'11230','name':'서울특별시 동대문구'}]
INTRO = '서울 중랑구입니다. 분진흡입차와 물청소차를 번갈아 운영하는 시범 노선이 있습니다. '
COMPARE = INTRO+'진공 청소만 하는 안과 물청소를 함께 하는 안의 운영비와 PM10을 비교해주세요.'
RAIN = '비가 그친 직후는 비교에서 따로 빼주세요.'
WINTER = INTRO+'겨울에 결빙 위험으로 물을 쓸 수 없을 때 대체 운행 일수를 보고 싶어요.'
MONITOR = INTRO+'청소 직후와 6시간 뒤의 노면 먼지 변화 중 어느 값을 성과로 써야 해요?'
NET = '차량 운행에서 새로 생긴 배출을 총감축에서 반영해주세요.'
SCOPE = '같은 노선·거리·작업 범위의 비교쌍'
DRY = ('짝 1 흡입안 운영비 30만원, 병행안 운영비 43만원, 흡입안 직접 재비산 PM10 감축 12kg, 병행안 직접 재비산 PM10 감축 18kg, '
       '흡입안 강우 후 경과 30시간, 병행안 강우 후 경과 24시간.')
WET = ('짝 2 흡입안 운영비 32만원, 병행안 운영비 55만원, 흡입안 직접 재비산 PM10 감축 10kg, 병행안 직접 재비산 PM10 감축 24kg, '
       '흡입안 강우 후 경과 18시간, 병행안 강우 후 경과 4시간.')
EXTRA = '짝 1 흡입안 자체 PM10 배출 2kg, 병행안 자체 PM10 배출 5kg.'
WINTER_COUNTS = '계획 물청소일 26일, 결빙 물청소 중지일 12일, 중지일 중 흡입 가능한 노면일 9일, 중지일 중 대체 배차 가능일 7일.'
MEASURE = '이동측정 배경 차감 PM10 농도'
OBS = ('청소구간 청소 전 70µg/m³, 청소구간 청소 직후 35µg/m³, 청소구간 지연 관측 59µg/m³. '
       '대조구간 청소 전 61µg/m³, 대조구간 청소 직후 52µg/m³, 대조구간 지연 관측 58µg/m³.')


def ask(text,state=None,**options):
    return respond(state,text,{'regions':REGIONS},today='2026-11-22',**options)


def work(state):
    return validate_result(state['result'])['document']['work']


def test_exclusion_and_net_only_compare_complete_pairs():
    planned = ask(COMPARE)
    assert planned['fields']['place']['code']=='11260' and planned['pending_recheck']['keys']==['events']
    selected = ask(DRY+' '+WET,planned)
    assert selected['pending_recheck']['keys']==['scope'] and 'costs' not in work(selected)
    available = ask(SCOPE,selected)
    assert work(available)['cost_gap']==360000 and work(available)['gross_gap']==20
    held = ask(RAIN,available)
    assert held['pending_recheck']['keys']==['rain_hours'] and 'costs' not in work(held)
    dry = ask('24시간',held)
    assert work(dry)['included']==['1'] and work(dry)['excluded']==['2']
    assert work(dry)['gross_gap']==6 and work(dry)['cost_gap']==130000
    net = ask(EXTRA,ask(NET,dry))
    assert work(net)['net']=={'a':10,'b':13} and work(net)['net_gap']==3
    assert '(18 − 5) − (12 − 2) = 3 kg' in [item.expression for item in build(net['result'])[1]]
    assert '같은 비교쌍 1개' in exports(net['result'])['html']
    changed = deepcopy(net['result'])
    changed['metrics'][0]['value']=2
    with pytest.raises(ValueError,match='일치하지'):
        validate_result(changed)


def test_incomplete_rain_data_and_follow_up_edits_keep_each_pair_intact():
    first = ask(SCOPE+' '+DRY+' 짝 2 병행안 운영비 30만원.',ask(COMPARE))
    held = ask('강우 직후 제외 시간 24시간 미만으로 적용해줘.',first)
    assert work(held)['included']==['1'] and work(held)['unconfirmed']==['2']
    ambiguous = ask('흡입안 운영비 32만원.',held)
    assert ambiguous['result']==held['result'] and '번호를 붙여' in ambiguous['clarification']['prompt']
    rows = checklist(held,REGIONS)
    reply = to_question(rows,{'events.2.a_rain':30,'events.2.b_rain':3})
    edited = ask(reply,held)
    assert work(edited)['excluded']==['2'] and work(edited)['unconfirmed']==[]
    winter = ask('결빙일 대체 운행도 계산해줘.',edited)
    assert winter['fields']['mode']=='winter'
    restored = ask(NET,winter)
    assert restored['fields']['mode']=='compare' and work(restored)['cost_gap']==130000
    moved = ask('서울 동대문구',restored)
    assert 'events' not in moved['fields'] and 'saved_modes' not in moved['fields']


def test_replacement_needs_same_dates_and_does_not_impute_capacity():
    initial = ask(WINTER)
    assert initial['pending_recheck']['keys']==['blocked'] and work(initial)=={}
    bounds = ask(WINTER_COUNTS,initial)
    assert work(bounds)=={'blocked':12,'water':14,'low':4,'high':7}
    assert 'max(0, 9 + 7 − 12) = 4 일' in [r.expression for r in build(bounds['result'])[1]]
    exact = ask('5일',bounds)
    assert work(exact)=={'blocked':12,'water':14,'substitute':5,'uncovered':7}
    assert method_for(exact['result'])=='sweeping_trial'
    conflict = ask('동시 충족일 8일.',exact)
    assert conflict['result']==exact['result']
    assert '교집합' in conflict['clarification']['prompt']
    revised = ask('중지일 중 대체 배차 가능일 6일.',exact)
    assert 'substitute' not in work(revised) and work(revised)['high']==6


def test_matched_observations_follow_time_changes_without_transferring_stale_readings():
    initial = ask(MONITOR)
    assert initial['fields']['late_hours']==6 and initial['pending_recheck']['keys']==['measure']
    pending = ask(OBS,ask(MEASURE,initial))
    assert pending['pending_recheck']['keys']==['matched'] and work(pending)=={}
    ready = ask('네',pending)
    assert work(ready)['now']=={'treated_delta':35,'control_delta':9,'adjusted':26}
    assert work(ready)['later']['adjusted']==8 and work(ready)['adjusted_drop']==18
    assert '(70 − 59) − (61 − 58) = 8 µg/m³' in [r.expression for r in build(ready['result'])[1]]
    wrong_unit = ask('청소구간 청소 직후 20g/m².',ready)
    assert wrong_unit['result']==ready['result']
    moved = ask('8시간 뒤로 바꿔줘.',ready)
    assert moved['fields']['late_hours']==8 and 'treated_later' not in moved['fields']
    assert moved['pending_recheck']['keys']==['treated_later']
    changed = ask('노면 침적 PM10 면적당 질량',ready)
    assert changed['fields']['measure']=='surface' and 'treated_pre' not in changed['fields']


def test_public_water_volume_is_opt_in_and_kept_separate_from_total_cost():
    planned = ask(COMPARE)
    assert WATER_CHOICE in planned['clarification']['choices'] and 'water_volume' not in work(planned)
    water = ask(WATER_CHOICE,planned)
    assert water['pending_recheck']['keys']==['wash_km']
    distance = ask('10km',water)
    assert work(distance)['water_volume']==[15,20] and 'costs' not in work(distance)
    ready = ask('용수 공급 단가 600원/톤.',distance)
    assert work(ready)['water_cost']==[9000,12000] and 'cost_gap' not in work(ready)
    assert '15–20톤 · 용수 구매비 9,000–12,000원' in ready['result']['summary']
    assert '10 × 1.5 = 15 톤' in [r.expression for r in build(ready['result'])[1]]
    assert any('공개 참고값' in item['basis'] for item in ready['result']['inputs'])


def test_seoul_public_water_tariff_fills_gap_with_source_and_scope():
    distance = ask('10km',ask(WATER_CHOICE,ask(COMPARE)))
    assert WATER_PRICE_CHOICE in distance['clarification']['choices'] and 'water_cost' not in work(distance)
    ready = ask(WATER_PRICE_CHOICE,distance)
    result = ready['result']
    assert not ready.get('clarification') and work(ready)['water_cost']==[19050,25400]
    assert '공개 요율 적용 용수 사용료 19,050–25,400원' in result['summary']
    assert not {'costs','cost_gap','gross','net'} & work(ready).keys()
    assert any(item['value']==1270 and item['source']==SOURCES['water_tariff']['url']
               for item in result['inputs'])
    assert '15톤 × 1m³/톤 × 1,270원/m³ = 19,050 원' in [row.expression for row in build(result)[1]]
    assert '25,400 원' in [row.expression for row in build(result)[2]]
    assert SOURCES['water_tariff']['url'] in exports(result)['html']
    assert any(row[0].key=='wash_price' and row[1]==1270 and row[2].startswith('공개 참고값')
               for row in checklist(ready,REGIONS))

    local = ask('용수 공급 단가 600원/톤으로 바꿔줘.',ready)
    assert work(local)['water_cost']==[9000,12000] and 'water_price_reference' not in local['fields']
    cleared = ask('서울시 일반용 상수도 참고 단가 적용을 취소해줘.',ready)
    assert 'water_cost' not in work(cleared) and WATER_PRICE_CHOICE in cleared['clarification']['choices']

    outside = respond(None,COMPARE.replace('서울 중랑구','대전 서구'),
                      {'regions':[dict(code='30170',name='대전광역시 서구')]},today='2026-11-22')
    outside = ask('10km',ask(WATER_CHOICE,outside))
    assert WATER_PRICE_CHOICE not in outside['clarification']['choices']
    assert 'water_cost' not in work(ask(WATER_PRICE_CHOICE,outside))


def test_weather_cutoff_keeps_other_incomplete_results_explicit():
    original = ask('같은 노선·거리·작업 범위의 비교쌍. 짝 1 흡입안 운영비 10만원, 병행안 운영비 12만원. '
                   '짝 2 흡입안 직접 재비산 PM10 감축 4kg, 병행안 직접 재비산 PM10 감축 -2kg.',ask(COMPARE))
    assert work(original)['cost_pairs']==['1'] and work(original)['mass_pairs']==['2']
    assert work(original)['gross_gap']==-6
    assert not {'net','net_gap'}&work(ask(NET,original)).keys()

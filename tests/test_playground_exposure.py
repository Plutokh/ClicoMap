from copy import deepcopy

import pytest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.planning.playground_exposure import PAIR, RELOCATE, SAME_DRY
from clicomap.reporting.calculation_record import build
from clicomap.reporting.model_implementation import method_for


REGIONS = [{'name':'대구광역시 북구','code':'27230'},{'name':'서울특별시 강남구','code':'11680'}]
INTRO = '대구 북구입니다. 학교 운동장을 흙에서 다른 마감으로 바꾸는 사업을 검토합니다. '
COMPARE = INTRO+'표면 개선과 방과후 사용시간 제한의 먼지 효과를 같은 기준으로 볼 수 있나요?'
DRY = INTRO+'건조한 날에만 이용시간을 제한하면 효과와 운영 불편이 어떻게 바뀌죠?'
MONITOR = INTRO+'운동장 센서 값과 학교 정문 측정값이 다를 때 어느 걸 써야 하나요?'
TWO = INTRO+'미세먼지 감소와 운동장 이용 감소를 둘 다 보여주세요.'
KEEP = '방과후 활동을 전면 금지할 수는 없어요.'
USE = '건조일 이용일수 10일, 기타 이용일수 10일. 일평균 참여 학생 수 20명. 기준 하루 이용시간 1시간. 제한 후 건조일 하루 이용시간 30분.'
PM = ('PM10. 기준 건조일 운동장 농도 40µg/m³, 기준 기타일 운동장 농도 20µg/m³. '
      '표면 개선 후 건조일 운동장 농도 25µg/m³, 표면 개선 후 기타일 운동장 농도 15µg/m³. ')
MEASURE = 'PM10 운동장 센서 농도 45µg/m³, 정문 센서 농도 30µg/m³.'


def ask(text,state=None,**options):
    return respond(state,text,{'regions':REGIONS},today='2026-11-22',**options)


def work(state):
    return validate_result(state['result'])['document']['work']


def test_surface_and_dry_limit_show_paired_quantities_and_preserve_open_play():
    pending = ask(KEEP,ask(COMPARE))
    assert pending['route']=='playground_exposure' and pending['fields']['keep_open']
    assert pending['pending_recheck']['keys']==['dry_days']
    pending = ask(USE,pending)
    assert pending['fields']['base_minutes']==60 and work(pending)['lost']==100
    assert pending['pending_recheck']['keys']==['pollutant']
    ready = ask(PM+SAME_DRY,pending)
    w = work(ready)
    assert [row['use'] for row in w['plans'].values()]==[400,400,300]
    assert [row['exposure'] for row in w['plans'].values()]==[12000,8000,8000]
    assert (w['surface_drop'],w['yard_drop'],w['lost'])==(4000,4000,100)
    assert w['assumed'] and w['net_drop'] is None
    assert method_for(ready['result'])=='playground_exposure'
    assert '12,000 − 8,000 = 4,000' in exports(ready['result'])['html']
    values = checklist(ready,REGIONS)
    assert any(s.key=='dry_restriction' and v==40 and '사용자 선택 가정' in label for s,v,label in values)
    assert to_question(values,{'restricted_minutes':45})=='제한 후 건조일 하루 이용시간 45 분'
    denied = ask('제한 후 건조일 하루 이용시간 0분.',ready)
    assert denied['result']==ready['result'] and '전면 금지 없이' in denied['messages'][-1]['content']


def test_dry_rule_preserves_operation_and_requires_replacement_evidence():
    state = ask('건조일 10일. 일평균 참여 학생 수 20명. 기준 하루 이용시간 1시간. 제한 후 건조일 하루 이용시간 30분.',ask(DRY))
    assert state['fields']['mode']=='dry_rule' and work(state)['lost']==100
    assert state['pending_recheck']['keys']==['pollutant']
    ready = ask('PM10, 기준 건조일 운동장 농도 40µg/m³. 시간 제한 후 건조일 운동장 농도 35µg/m³.',state)
    assert work(ready)['yard_drop']==4500
    moved = ask(RELOCATE,ready)
    assert work(moved)['net_drop'] is None
    assert moved['pending_recheck']['keys']==['replacement']
    better = ask('대체 장소 활동시간 농도 30µg/m³.',moved)
    assert work(better)['net_drop']==1500
    worse = ask('대체활동 농도 50µg/m³.',better)
    assert work(worse)['net_drop']==-500
    assert any('4,500 − (100 × 50) = -500' in s.expression for s in build(worse['result'])[1])
    changed = ask('PM10 말고 PM2.5로 바꿔줘.',worse)
    assert work(changed)['yard_drop'] is None and work(changed)['lost']==100
    assert 'replacement' not in changed['fields']
    none = ask('건조일 0일.',ask(DRY))
    assert work(none)['lost']==0 and not none.get('pending_recheck')


def test_sensor_comparison_checks_pairing_and_avoids_source_attribution():
    pending = ask(MONITOR)
    assert pending['fields']['mode']=='monitor'
    assert '운동장 센서 자료를 우선' in pending['result']['summary']
    measured = ask(MEASURE,pending)
    assert measured['pending_recheck']['keys']==['pair'] and work(measured)['pair'] is None
    paired = ask(PAIR,measured)
    assert work(paired)['pair']==15
    assert work(ask('네, 모두 같아요.',measured))['pair']==15
    assert '45 − 30 = 15 µg/m³' in build(paired['result'])[1][0].expression
    assert '풍향·교통·활동 기록' in paired['result']['summary']
    altered = ask('정문 센서 농도 25µg/m³.',paired)
    assert work(altered)['pair'] is None and altered['pending_recheck']['keys']==['pair']
    switched = ask('지역은 서울 강남구.',paired)
    assert not switched['result']['metrics'] and 'yard_sensor' not in switched['fields']


def test_zero_other_day_and_mutated_result():
    state = ask('기타 이용일수 0일.',ask(USE,ask(TWO)))
    calibrated = ask('PM10 기준 건조일 운동장 농도 40µg/m³. 표면 개선 후 건조일 운동장 농도 25µg/m³. '+SAME_DRY,state)
    assert work(calibrated)['surface_drop']==3000 and not calibrated.get('pending_recheck')
    long_term = ask('건조일 370일.',calibrated)
    assert work(long_term)['lost']==3700
    changed = deepcopy(calibrated['result'])
    changed['metrics'][0]['value']=99
    with pytest.raises(ValueError,match='일치하지'):
        validate_result(changed)

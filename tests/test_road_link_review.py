from copy import deepcopy

import pytest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.planning.road_link_review import AP42, COMMON_AXIS, MATCHED_MASS, SILT_FIXED
from clicomap.reporting.calculation_record import build
from clicomap.reporting.model_implementation import method_for


REGIONS = [{'code':'41271','name':'경기도 안산시 상록구'},{'code':'41273','name':'경기도 안산시 단원구'},
           {'code':'41390','name':'경기도 시흥시'}]
INTRO = '경기 안산시입니다. 산단 통근로와 화물차 통행로의 속도와 도로 먼지 자료를 보유했습니다. '
COMPARE = INTRO+'도로 길이와 차로 수가 다를 때 같은 청소 횟수 기준으로 효과를 어떻게 비교하나요?'
DATES_ONLY = '두 구간 모두 동일한 날짜 자료를 써주세요.'
ALIGN = INTRO+'청소구간과 교통량 센서 구간이 겹치지 않으면 거리를 어떻게 맞추나요?'
LANE = INTRO+'화물차 통행을 한 차로로 모으면 해당 차로의 재비산이 얼마나 늘어요?'
DECOMP = INTRO+'청소로 줄어든 입자와 통행량 변화로 줄어든 입자를 따로 보고 싶어요.'
GEOMETRY = ('통근로 길이 2km, 통근로 전체 차로 3차로, 통근로 청소 차로 2차로. '
            '화물로 길이 3km, 화물로 전체 차로 2차로, 화물로 전체 차로 청소.')
DATES = ('통근로 관측일 2026-02-02, 2026-02-03, 2026-02-04. '
         '화물로 관측일 2026-02-03, 2026-02-04, 2026-02-05.')
MASSES = '통근로 공통 날짜 직접 PM10 감축 6kg. 화물로 공통 날짜 직접 PM10 감축 3.6kg.'
SPANS = '청소구간 거리표 0–800m. 센서 대표구간 거리표 600–1200m.'
TRAFFIC = ('대상 차로 길이 2km. 기준 차로 경량차 통과 400대, 기준 차로 화물차 통과 100대. '
           '변경 차로 경량차 통과 400대, 변경 차로 화물차 통과 200대. 경량차 평균 운행중량 2톤, 화물차 평균 운행중량 12톤.')
EXPOSURE = ('기준 교통 주행량 1,000대·km, 변경 교통 주행량 800대·km. '
            '기준 전체 차군 평균중량 4톤, 변경 전체 차군 평균중량 5톤.')
SILT = '기준 실트부하 0.30g/m², 변경 실트부하 0.12g/m². 기준 평균 속도 45km/h, 변경 평균 속도 40km/h.'
FIXED = '기준 실트부하 0.30g/m². 기준 평균 속도 45km/h, 변경 평균 속도 40km/h.'


def ask(text,state=None,**options):
    return respond(state,text,{'regions':REGIONS},today='2026-11-22',**options)


def work(state):
    return validate_result(state['result'])['document']['work']


def test_common_dates_and_actual_cleaned_lanes_drive_intensity_denominator():
    first = ask(COMPARE)
    assert first['fields']['place']['name'].endswith('안산시')
    same = ask(DATES_ONLY,first)
    assert same['pending_recheck']['keys']==['a_dates','b_dates']
    geometry = ask(GEOMETRY,ask(DATES,same))
    assert geometry['pending_recheck']['keys']==['passes']
    assert work(geometry)['roads']['a']['one_pass']==4
    assert work(geometry)['roads']['b']['one_pass']==6
    scoped = ask(MASSES,ask('3회',geometry))
    assert scoped['pending_recheck']['keys']==['matched_mass']
    assert 'intensity' not in work(scoped)['roads']['a']
    ready = ask(MATCHED_MASS,scoped)
    assert work(ready)['dates']==['2026-02-03','2026-02-04']
    assert work(ready)['roads']['a']['intensity']==.5
    assert work(ready)['roads']['b']['intensity']==.2
    assert '6 ÷ 12 ≈ 0.5 kg/차로·km' in exports(ready['result'])['html']
    changed = ask('화물로 관측일 2026-02-04.',ready)
    assert work(changed)['dates']==['2026-02-04']
    assert 'intensity' not in work(changed)['roads']['a'] and 'a_mass' not in changed['fields']
    rejected = ask('화물로 관측일 2026-02-03부터 2026-02-10까지.',ready)
    assert rejected['result']==ready['result'] and '실제 관측일' in rejected['clarification']['prompt']
    disjoint = ask('화물로 관측일 2026-02-12.',ready)
    assert work(disjoint)['dates']==[] and work(disjoint)['roads']['a']['activity']==12


def test_sensor_geometry_requires_matching_axis_and_never_expands_traffic_scope():
    s = ask(SPANS,ask(ALIGN))
    assert work(s)=={} and s['pending_recheck']['keys']==['axis']
    ready = ask('네',s)
    assert work(ready)==dict(shared=200,clean_only=600,sensor_only=400,clean_share=25)
    assert method_for(ready['result'])=='road_link_review'
    assert 'max(0, min(800, 1,200) − max(0, 600)) = 200 m' in [r.expression for r in build(ready['result'])[1]]
    structured = to_question(checklist(ready,REGIONS),{'sensor_span':'900–1200m'})
    disjoint = ask(structured,ready)
    assert work(disjoint)['shared']==0 and work(disjoint)['clean_only']==800
    invalid = ask('센서 구간 거리표 1500–900m.',ready)
    assert invalid['result']==ready['result'] and '거리표' in invalid['clarification']['prompt']


def test_target_lane_uses_average_of_all_vehicles_and_a_scoped_dry_reference():
    initial = ask(TRAFFIC,ask(LANE))
    assert initial['pending_recheck']['keys']==['ap42'] and 'emissions' not in work(initial)
    row = work(initial)['traffic']
    assert row['before']['weight']==4 and row['after']['weight']==pytest.approx(16/3)
    assert row['before']['vkt']==1000 and row['after']['vkt']==1200
    ready = ask(AP42+' '+SILT_FIXED+' '+FIXED,initial)
    assert work(ready)['silt']==[.3,.3] and work(ready)['change']>0
    expected = .62 * .3**.91 * ((16/3*1000/907.18474)**1.02 * 1200 - (4*1000/907.18474)**1.02 * 1000)/1000
    assert work(ready)['change']==pytest.approx(expected)
    invalid = ask('변경 평균 속도 100km/h.',ready)
    assert invalid['result']==ready['result'] and '시험 범위' in invalid['clarification']['prompt']


def test_road_and_traffic_change_decomposition_sums_exactly_to_crossover_result():
    query = ask(EXPOSURE,ask(DECOMP))
    dry = ask(AP42+' '+SILT,query)
    result = work(dry)
    assert set(result['emissions'])=={'00','01','10','11'}
    assert result['clean']>0 and result['traffic_effect']<0
    assert result['clean']+result['traffic_effect']==pytest.approx(-result['change'])
    assert '÷ 2' in build(dry['result'])[1][0].expression
    next_region = ask('경기 시흥시',dry)
    assert 'before_vkt' not in next_region['fields'] and next_region['fields']['place']['code']=='41390'
    row = deepcopy(dry['result'])
    row['metrics'][0]['value']=0
    with pytest.raises(ValueError,match='일치하지'):
        validate_result(row)


def test_paved_road_record_and_followup_use_captured_coefficients(monkeypatch):
    import json
    from clicomap.data_access import road_dust
    from clicomap.reporting.road_link_review import build as build_road

    state=ask(AP42+' '+SILT,ask(EXPOSURE,ask(DECOMP)))
    result=state['result']
    reference=result['document']['source_snapshot']['paved_reference']
    assert reference['factors']['k_g_vkt']['PM10']==.62
    historical=build_road(**result['adapter_request'],include_paved_reference=False)
    assert validate_result(historical)==historical

    def unavailable():
        raise OSError('test fixture unavailable')

    monkeypatch.setattr(road_dust,'load_road_dust',unavailable)
    assert validate_result(json.loads(exports(result)['json']))==result
    changed=ask('변경 실트부하 0.20g/m².',state)
    assert work(changed)['silt']==[.30,.20]
    assert changed['result']['document']['source_snapshot']['paved_reference']==reference
    assert work(changed)['clean']<work(state)['clean']


def test_zero_traffic_needs_no_fleet_weight_or_speed():
    ready = ask(AP42+' 기준 실트부하 0.3g/m², 변경 실트부하 0.12g/m². 기준 평균 속도 45km/h.',
                ask('기준 교통 주행량 1,000대·km, 변경 교통 주행량 0대·km. 기준 전체 차군 평균중량 4톤.',ask(DECOMP)))
    assert not ready['clarification']
    actual = work(ready)
    assert actual['emissions']['01']==actual['emissions']['11']==0
    assert actual['clean']+actual['traffic_effect']==pytest.approx(actual['emissions']['00'])
    assert not any(i['label']=='변경 전체 차군 평균중량 환산' for i in ready['result']['inputs'])

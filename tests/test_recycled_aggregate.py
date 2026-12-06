from copy import deepcopy

import pytest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.planning.recycled_aggregate import DISJOINT, DRY_WIND, SCENARIO, SEQUENTIAL
from clicomap.reporting.calculation_record import build
from clicomap.reporting.model_implementation import method_for


REGIONS = [{'name':'경상남도 김해시','code':'48250'},{'name':'경상남도 진주시','code':'48170'}]
INTRO = '경남 김해시입니다. 아파트 단지 주변에서 재활용 골재를 쌓아두고 공사합니다. '
COST = INTRO+'이동식 밀폐막과 작업 구역 내 물 분무의 설치·운영비를 비교해주세요.'
COMBINE = INTRO+'바람이 강한 날 골재 더미 높이 제한까지 함께 하면 효과를 어떻게 합산하죠?'
COVER = INTRO+'실제 풍속과 골재 수분을 기록하지 않은 날의 효과 추정에 제한이 있나요?'
MONITOR = INTRO+'사업장 먼지가 다른 현장에서 온 먼지와 섞일 때 결과를 어떻게 표현하나요?'
STRICT = '먼저 직접 측정한 값만 써주세요.'
BUDGET = '비교 운영기간 12개월. 밀폐막 설치비 1,800만원, 밀폐막 기간 운영비 420만원. 분무 설치비 950만원, 분무 기간 운영비 960만원.'
SETTLEMENT = ('밀폐막 설치비 결산 1,800만원, 밀폐막 기간 운영비 결산 420만원. '
              '분무 설치비 결산 950만원, 분무 기간 운영비 결산 960만원.')
MASSES = ('상하차 기준 직접 PM10 실측 150kg. 상하차 동시 시행 후 직접 PM10 실측 91kg. '
          '표면 풍식 기준 직접 PM10 실측 82kg. 표면 풍식 동시 시행 후 직접 PM10 실측 42kg.')
RATES = '같은 배출원 기준 직접 PM10 200kg. 밀폐막 순차 저감률 30%, 분무 순차 저감률 20%, 높이 제한 순차 저감률 25%.'
VALID_DAYS = '평가 작업일 20일. 풍속 유효일 16일, 수분 유효일 14일.'
WIND = ('동일 조건 독립 교란 구간 3회. 기존 더미 건조 노출면적 600m², 기존 더미 표면 마찰속도 1.1m/s, 기존 더미 임계 마찰속도 0.8m/s. '
        '높이 제한 더미 건조 노출면적 700m², 높이 제한 더미 표면 마찰속도 0.85m/s, 높이 제한 더미 임계 마찰속도 0.8m/s.')
PROBES = 'PM10 상풍 센서 농도 실측 27µg/m³, 하풍 센서 농도 실측 44µg/m³.'


def ask(text,state=None,**options):
    return respond(state,text,{'regions':REGIONS},today='2026-11-22',**options)


def work(state):
    return validate_result(state['result'])['document']['work']


def test_settled_costs_stay_distinct_from_scenario_amounts():
    assumed = ask(BUDGET,ask(COST))
    assert work(assumed)['cost_gap']==-3_100_000
    strict = ask(STRICT,assumed)
    assert strict['fields']['records_only'] and work(strict)['cost_gap'] is None
    assert strict['pending_recheck']['keys']==['screen_install']
    assert not any(item['unit']=='원' for item in strict['result']['inputs'])
    checklist_rows = checklist(strict,REGIONS)
    assert to_question(checklist_rows,{'screen_install':18000000})=='이동식 밀폐막 설치비 결산 18000000 원'
    ready = ask(SETTLEMENT,strict)
    assert work(ready)['costs']==dict(screen=22_200_000,mist=19_100_000)
    assert work(ready)['cost_gap']==-3_100_000
    assert method_for(ready['result'])=='recycled_aggregate'
    assert '18,000,000 + 4,200,000 = 22,200,000 원' in exports(ready['result'])['html']
    amended = ask('분무 기간 운영비 1,000만원.',ready)
    assert work(amended)['costs']['mist'] is None
    hypothetical = ask('분무 기간 운영비 결산 1,000만원으로 가정할게요.',ready)
    assert work(hypothetical)['costs']['mist'] is None
    assert work(ask(SCENARIO,amended))['cost_gap']==-2_700_000
    assert 'screen_install' not in ask('지역은 경남 진주시.',ready)['fields']


def test_joint_and_sequence_need_their_distinct_evidence_denominators():
    held = ask(MASSES,ask(COMBINE))
    assert held['pending_recheck']['keys']==['disjoint']
    assert work(held)['combined'] is None
    ready = ask(DISJOINT,held)
    assert work(ready)['combined']==99
    assert [row['cut'] for row in work(ready)['sources'].values()]==[59,40]
    assert any('59 + 40 = 99 kg' in row.expression for row in build(ready['result'])[1])
    single = ask(RATES,ask(COMBINE))
    assert single['pending_recheck']['keys']==['sequential'] and work(single)['sequence_cut'] is None
    calculated = ask(SEQUENTIAL,single)
    assert work(calculated)['remaining']==pytest.approx(84)
    assert work(calculated)['sequence_cut']==pytest.approx(116)
    changed = deepcopy(calculated['result'])
    changed['metrics'][0]['value']=75
    with pytest.raises(ValueError,match='일치하지'):
        validate_result(changed)


def test_coverage_reports_an_intersection_without_inventing_inputs():
    assert '누락일 배출은 보류' in ask(COVER)['result']['summary']
    initial = ask(VALID_DAYS,ask(COVER))
    assert work(initial)['coverage']==dict(low=10,high=14,applicable=None,missing=None,pct=None)
    assert initial['pending_recheck']['keys']==['matched_days']
    exact = ask('동시 유효일 12일.',initial)
    assert work(exact)['coverage']==dict(low=10,high=14,applicable=12,missing=8,pct=60)
    held = ask('동시 유효일 9일.',initial)
    assert held['result']==initial['result'] and '반드시 겹쳐야' in held['messages'][-1]['content']
    inferred = ask('풍속 유효일 20일.',initial)
    assert work(inferred)['coverage']['applicable']==14 and not inferred.get('pending_recheck')


def test_wind_estimate_uses_each_geometry_and_surface_threshold_only_under_permission():
    ready = ask(WIND,ask(DRY_WIND,ask(COMBINE)))
    w = work(ready)
    assert w['wind_estimates']['base']['kg']==pytest.approx(11.448)
    assert w['wind_estimates']['height']['kg']==pytest.approx(1.46475)
    assert w['wind_cut']==pytest.approx(9.98325)
    assert 'AP-42 모형 추정' in ready['result']['metrics'][0]['basis']
    assert '기존 더미 표면 마찰속도' in [r.label for r in build(ready['result'])[0]]
    held = ask(STRICT,ready)
    assert not held['result']['metrics'] and work(held)['wind_cut'] is None


def test_mixed_sites_need_pairs_and_keep_signed_difference():
    initial = ask(MONITOR)
    assert '다른 현장과 이동 경로' in initial['result']['summary']
    values = ask(PROBES,ask(STRICT,initial))
    assert values['pending_recheck']['keys']==['paired'] and work(values)['excess'] is None
    paired = ask('네, 모두 같아요.',values)
    assert work(paired)['excess']==17
    assert '44 − 27 = 17 µg/m³' in build(paired['result'])[1][0].expression
    recheck = ask('하풍 센서 농도 실측 25µg/m³.',paired)
    assert work(recheck)['excess'] is None
    assert work(ask('네.',recheck))['excess']==-2
    assert 'upwind' not in ask('PM10 말고 PM2.5로 바꿔주세요.',paired)['fields']

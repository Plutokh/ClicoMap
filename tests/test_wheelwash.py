from copy import deepcopy

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import exports,respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist,to_question
from clicomap.reporting.calculation_record import build
from clicomap.reporting.model_implementation import method_for
from clicomap.reporting.wheelwash import summary_columns


REGIONS=[{'code':'41450','name':'경기도 하남시'},{'code':'41360','name':'경기도 남양주시'}]
INTRO='경기 하남시입니다. 토공사 현장 두 곳이 같은 덤프트럭 동선을 쓰고 있습니다. '
OPEN=INTRO+'입구 세륜장 두 곳을 각각 설치할지 공용 한 곳으로 운영할지 비교해주세요.'
GROWTH=INTRO+'반출 토사가 늘어 하루 트럭이 70대에서 120대로 바뀌면 비용이 얼마나 달라져요?'
VARIABLES='평가 가동일 10일. 개별안 대당 세륜 운영비 4,000원/대, 공용안 대당 세륜 운영비 3,500원/대.'
COST=('하루 덤프트럭 통과 70대/일. '+VARIABLES+' 개별안 2곳 고정비 합계 1,200만원, 공용안 1곳 고정비 700만원.')
CAP=('A 현장 첨두 도착률 42대/시간, B 현장 첨두 도착률 30대/시간, 공용 구간 동시 첨두 도착률 55대/시간. '
     'A 세륜장 시간당 처리능력 55대/시간, B 세륜장 시간당 처리능력 45대/시간, 공용 세륜장 시간당 처리능력 50대/시간.')
IDLE='덤프트럭 공회전 배출도 같이 검토해주세요.'
TIMES='NOx 공회전 배출계수 180g/시간. 개별안 대당 실제 공회전 2분/대, 공용안 대당 실제 공회전 5분/대.'
ATTR=INTRO+'현장 경계 밖 측정소 한 곳으로 두 현장의 기여를 나눌 수 있나요?'
OVERLAP=INTRO+'포장·세륜·덮개가 같은 배출에 겹쳐 적용될 때 계산 순서를 보여주세요.'
STAGES='중복 적용 전 기준 배출량 1,000kg. 포장 순차 감축률 40%, 세륜 순차 감축률 30%, 덮개 순차 감축률 20%.'
ROAD=('같은 건조 포장도로 조건. PM10 도로 재비산. 평가 가동일 10일. 포장구간 하루 전체 교통량 2,000대/일, '
      '같은 포장구간 길이 0.5km, 포장구간 전체 차군 평균 중량 10톤, 포장구간 전체 차군 평균 속도 20km/시간. '
      '개별안 노면 실트부하 0.8g/m², 공용안 노면 실트부하 0.55g/m².')


def ask(text,state=None,**options):
    return respond(state,text,{'regions':REGIONS},today='2026-11-22',**options)


def work(state):
    return validate_result(state['result'])['document']['work']


def test_common_lanes_compare_period_cost_and_coincident_capacity():
    start=ask(OPEN)
    assert start['route']=='wheelwash'
    assert start['pending_recheck']['keys']==['trips']
    state=ask(CAP,ask(COST,start))
    w=work(state)
    assert [p['total'] for p in w['plans'].values()]==[14_800_000,9_450_000]
    assert w['shared_margin']==-5 and w['shared_ok'] is False and w['separate_ok'] is True
    assert '동시 첨두 처리능력이 부족' in state['result']['summary']
    record=build(state['result'])
    assert any('50 − 55 = -5 대/시간' in row.expression for row in summary_columns(state['result'],record)[1])
    assert method_for(state['result'])=='wheelwash' and '171403033' in exports(state['result'])['html']
    changed=ask('공용 세륜장 시간당 처리능력 60대/시간.',state)
    assert work(changed)['shared_margin']==5
    changed_result=changed['result']
    assert any('도착 55 대/시간 · 처리 60 대/시간' in row.expression
               for row in summary_columns(changed_result,build(changed_result))[0])
    for invalid in ('공용 구간 동시 첨두 도착률 80대/시간.','공용안 대당 세륜 운영비 3500원/일.'):
        held=ask(invalid,changed)
        assert held['result']==changed['result'] and held['fields']==changed['fields']
    raised=ask('하루 덤프트럭 통과 120대/일.',changed)
    assert work(raised)['shared_margin'] is None and raised['fields']['shared_capacity']==60


def test_pending_cost_unit_and_new_operating_days_are_both_applied():
    initial=ask(CAP,ask(COST,ask(OPEN)))
    pending=ask('공용안 대당 세륜 운영비 3,800원/일.',initial)
    assert pending['pending_recheck']['keys']==['shared_unit'] and pending['result']==initial['result']
    after=ask('3,800원/대로 하고 평가 가동일은 12일로 바꿔줘.',pending)
    assert not after['clarification'] and (after['fields']['shared_unit'],after['fields']['days'])==(3800,12)
    assert work(after)['plans']['shared']['total']==10_192_000


def test_daily_growth_does_not_invent_new_hourly_peak_or_idle():
    start=ask(GROWTH)
    assert [start['fields'][key] for key in ('trips','next_trips')]==[70,120]
    assert start['pending_recheck']['keys']==['days']
    state=ask(VARIABLES,start)
    w=work(state)
    assert [p['increase'] for p in w['plans'].values()]==[2_000_000,1_750_000]
    assert w['shared_margin'] is None and w['plans']['sep']['idle'] is None
    assert any('(120 − 70) × 10 × 3,500 = 1,750,000 원' in row.expression for row in build(state['result'])[1])


def test_engine_idle_stays_separate_and_factor_is_reset_for_new_species():
    state=ask(TIMES,ask(IDLE,ask(COST,ask(OPEN))))
    assert [p['idle'] for p in work(state)['plans'].values()]==pytest.approx([4.2,10.5])
    assert '6.3 kg' in state['result']['summary'] and 'NOx' in state['result']['summary']
    assert work(state)['road']['sep']['kg'] is None
    assert state['result']['tables']['기간 비용과 용량'][1]['총비용 (원)']==9_450_000
    other=ask('NOx 말고 PM2.5를 계산할게요.',state)
    assert other['fields']['idle_species']=='PM2.5' and 'idle_factor' not in other['fields']
    assert work(other)['plans']['shared']['idle'] is None
    invalid=deepcopy(state['result'])
    invalid['metrics'][0]['value']=123
    with pytest.raises(ValueError,match='일치하지'):
        validate_result(invalid)


def test_ap42_requires_scope_and_whole_fleet_and_leaves_station_unsplit():
    state=ask(ROAD,ask(OPEN))
    w=work(state)
    assert w['vkt']==10_000
    assert [r['kg'] for r in w['road'].values()]==pytest.approx([.62*x**.91*10**1.02*10 for x in (.8,.55)])
    assert '13.2.1_paved_roads.pdf' in exports(state['result'])['html']
    wrong=ask('포장구간 전체 차군 평균 중량 60톤.',state)
    assert '1.8~38' in wrong['messages'][-1]['content'] and wrong['result']==state['result']
    measured=ask(ATTR,state)
    assert not measured['result']['metrics'] and '상풍·하풍' in measured['result']['summary']


def test_capss_grade_is_a_reference_for_the_selected_alt_only():
    incomplete = ask(ROAD.split('개별안 노면 실트부하')[0],ask(OPEN))
    reference = ask('개별안 CAPSS 일반시도 적용',incomplete)
    assert reference['pending_recheck']['keys']==['silt_shr']
    assert work(reference)['road']['shr']['kg'] is None
    assert work(reference)['road']['sep']['kg']==pytest.approx(.62*.06**.91*10**1.02*10)
    assert any('표 12-3' in row['basis'] for row in reference['result']['inputs'])
    assert any('0.06^0.91' in row.expression for row in build(reference['result'])[1])
    both = ask('공용안 노면 실트부하 0.04g/m²',reference)
    assert work(both)['road']['shr']['kg'] is not None
    override = ask('개별안 노면 실트부하 0.8g/m²',both)
    assert not any('표 12-3' in row['basis'] for row in override['result']['inputs'])
    wrong = ask('개별안 CAPSS 특광역시도(인천) 적용',incomplete)
    assert '대상 지역을 확인' in wrong['messages'][-1]['content']


def test_sequential_controls_need_a_common_remaining_denominator():
    pending=ask(STAGES,ask(OVERLAP))
    assert pending['pending_recheck']['keys']==['same_stream']
    rows=checklist(pending,REGIONS)
    text=to_question(rows,{'same_stream':'confirmed'})
    done=ask(text,pending)
    w=work(done)
    assert (w['remaining'],w['removed'])==pytest.approx((336,664))
    assert [r['removed'] for r in w['stages']]==pytest.approx([400,180,84])
    assert any('420 × (1 − 20%) = 336 kg' in row.expression for row in build(done['result'])[1])


def test_live_candidate_gate_protects_previous_conditions(monkeypatch):
    state=ask(OPEN)
    monkeypatch.setattr(provider,'request_json',lambda *_a,**_k: {'input_ids':[]})
    rejected=ask(COST,state,config=object(),use_llm=True)
    assert rejected['fields']==state['fields'] and rejected['result']==state['result']
    assert rejected['extraction']['interpreter']=='llm_rejected'

    def accepted(_prompt,payload,_schema,**_):
        assert all(row['quote'] in payload['question'] for row in payload['source_inputs'])
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',accepted)
    valid=ask(COST,state,config=object(),use_llm=True)
    assert valid['extraction']['interpreter']=='compatible_llm' and work(valid)['plans']['shared']['total']==9_450_000

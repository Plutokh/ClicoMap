from copy import deepcopy

import pytest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.corridor_restriction_question import HISTORY_CHOICE
from clicomap.assistant.structured_retry import checklist
from clicomap.planning.corridor_restriction import historical_counts
from clicomap.reporting.calculation_record import build


INTRO = '서울 강남구입니다. 테헤란로 한 구간에서 5등급 차량만 출근 시간에 제한할 계획입니다. '
OPEN = INTRO+'2027년 1월 첫 두 평일에만 시행하면 대상 통행량과 NOx가 얼마나 바뀔까요?'
EXEMPT = '긴급 차량과 통학차는 면제입니다.'
HOURS = '오전 7시부터 10시까지 양방향으로 계산해줘.'
SHARES = '5등급 비중 10%, 면제 비중 20%.'
SENSITIVITY = '준수율이 80%에서 50%로 내려가고 우회거리가 2km 늘면 순감축이 달라져요?'
REACTION = '미운행 비중 75%, 우회 비중 25%.'
FACTORS = '원래 구간 거리 4km, 기준안 우회 거리 5km, 원래 구간 5등급 NOx 계수 4g/km, 우회구간 5등급 NOx 계수 6g/km.'
SENSOR = INTRO+'한 교통센서가 고장 난 날을 누락으로 남기면서 기준 주행량을 잡는 방법이 궁금합니다.'
REGIONS = [{'code':'11680','name':'서울특별시 강남구'},{'code':'11440','name':'서울특별시 마포구'}]


def ask(text,state=None,**kwargs):
    return respond(state,text,{'regions':REGIONS},today='2026-11-22',**kwargs)


def work(state):
    assert state['route']=='corridor_restriction'
    return state['result']['document']['work']


def test_first_two_workdays_and_exemptions_lead_to_real_paired_public_reference():
    state = ask(OPEN)
    assert work(state)['dates'] == ['2027-01-04','2027-01-05']
    assert state['pending_recheck']['keys']==['hours']
    assert work(state)['traffic'] is None
    state = ask(EXEMPT,state)
    assert '긴급 차량과 통학차' in state['fields']['exemption_note']
    assert '면제 조건에' in state['result']['summary']
    assert 'exempt_pct' not in state['fields']
    state = ask(HOURS,state)
    assert HISTORY_CHOICE in state['clarification']['choices']
    state = ask(HISTORY_CHOICE,state)
    result = validate_result(state['result'])
    counts = work(state)
    assert counts['history']['total']==189216 and counts['history']['days']==18
    assert counts['traffic']==21024 and counts['eligible'] is None
    inputs,equations,outputs = build(result)
    assert '189,216 ÷ 18 = 10,512 대/일' in [row.expression for row in equations]
    assert any('21,024 대' in row.expression for row in outputs)
    assert '2025년 1월 TOPIS' in result['summary']
    labels = {field.key:(value,basis) for field,value,basis in checklist(state,REGIONS)}
    assert labels['traffic_total']==(21024,'공개 교통량 대용값 · 2025년 1월')
    assert labels['dates'][1]=='공개 달력 적용'
    assert '189,216 ÷ 18' in exports(result)['html']
    assert historical_counts([7,10],'toward_posco')['rows'][0]['count']==3734
    other = ask('선릉역 D-42의 2026년 1월 공개 교통량을 참고값으로 사용해줘.',state)
    assert other['result'] is None and '2025년 1월' in other['clarification']['prompt']


def test_two_compliance_cases_calculate_cancellations_detours_and_signed_net_nox():
    state = None
    for text in (OPEN,EXEMPT,HOURS,HISTORY_CHOICE,SHARES,SENSITIVITY,REACTION,FACTORS):
        state = ask(text,state)
    data = work(state)
    assert data['grade']==pytest.approx(2102.4)
    assert data['eligible']==pytest.approx(1681.92)
    assert data['scenarios']['base']['cancelled']==pytest.approx(1009.152)
    assert data['scenarios']['after']['detour_distance']==7
    assert data['scenarios']['base']['net_nox']==pytest.approx(11.437056)
    assert data['scenarios']['after']['net_nox']==pytest.approx(4.62528)
    assert data['net_change']==pytest.approx(-6.811776)
    from clicomap.reporting.corridor_restriction import summary_columns

    proof = summary_columns(state['result'],build(state['result']))
    assert any('10,512대/일' in entry.expression for entry in proof[0])
    assert '11.437056' in proof[1][0].expression
    assert '11.437056 kg' == proof[2][0].expression
    changed = deepcopy(state['result'])
    changed['metrics'][0]['value']=10
    with pytest.raises(ValueError,match='일치하지'):
        validate_result(changed)
    mixed = ask('미운행 비중 10%, 우회 비중 10%.',state)
    assert work(mixed)['scenarios']['base']['unknown_response']==pytest.approx(1076.4288)
    assert '미분류' in mixed['result']['summary']


def test_road_correction_carries_traffic_scope_then_calculates_only_with_confirmed_dates():
    from clicomap.reporting.corridor_restriction import summary_columns

    state = ask('서울 강남구에서 배출가스 5등급 차량만 12월 평일 이틀 운행 못 하게 하면 다른 길로 돌아가는 것도 감안해 주세요.')
    state = ask('강남대로가 아니라 테헤란로 쪽이에요.',state)
    assert state['fields']['corridor']=='테헤란로' and state['fields']['place']['code']=='11680'
    assert state['fields']['grade']==5 and state['pending_recheck']['keys']==['dates']
    assert '12월 평일 2일' in state['clarification']['prompt'] and not work(state)['dates']
    assert any('12월 평일 2일' in row.expression for row in summary_columns(state['result'],build(state['result']))[0])
    for text in ('시행일 2026-12-07, 2026-12-08.',HOURS,'면제 제외 5등급 통행량 500대.',
                 '준수율 80%.',REACTION,FACTORS):
        state=ask(text,state)
    result=validate_result(state['result'])
    assert work(state)['scenarios']['base']['net_nox']==pytest.approx(3.4)
    proof=summary_columns(result,build(result))
    assert '3.4 kg' in proof[2][0].expression and '3.4 kg' in proof[1][0].expression


def test_missing_sensor_day_never_uses_prior_or_zero_and_zero_observation_is_valid():
    state = ask(SENSOR)
    assert state['pending_recheck']['keys']==['dates']
    assert '결측' in state['result']['summary']
    for text in ('시행일 2027-01-04, 2027-01-05.',HOURS,HISTORY_CHOICE,
                 '2027-01-04 교통량 0대, 2027-01-05는 센서 고장.'):
        state = ask(text,state)
    data = work(state)
    assert data['observed_count']==1 and data['observed_subtotal']==0
    assert data['traffic'] is None
    assert state['result']['tables']['일별 관측과 결측'][1]['자료 상태']=='결측 신고'
    resolved = ask('2027-01-05 관측 교통량 120대입니다.',state)
    assert work(resolved)['traffic_basis']=='observed' and work(resolved)['traffic']==120
    switched = ask('07:00–09:00로 변경합니다.',resolved)
    assert 'observations' not in switched['fields'] and 'eligible_total' not in switched['fields']
    assert work(switched)['traffic_basis']=='historical'
    ambiguous = ask('오후 7시 30분~10시로 바꿔줘.',resolved)
    assert ambiguous['result'] is None
    assert '정각' in ambiguous['clarification']['prompt']


def test_eligible_count_and_changed_exemption_geometry_keep_their_own_scope():
    state = ask(HOURS,ask(OPEN))
    state = ask('면제 제외 5등급 통행량 500대.',state)
    assert work(state)['eligible']==500
    state = ask('80%',state)
    assert work(state)['scenarios']['base']['obey']==400
    state = ask('긴급차량만 면제.',state)
    assert 'eligible_total' not in state['fields']
    assert work(state)['eligible'] is None
    state = ask('서울 마포구로 변경.',state)
    assert state['fields']['place']['code']=='11440'
    assert work(state)['history'] is None


def test_provider_checks_original_quotes_keeps_old_result_on_incomplete_edit(monkeypatch):
    from clicomap.assistant import provider

    seen = []
    def choose(_,payload,schema,**_options):
        seen.append(payload)
        assert all(row['quote'] in payload['question'] for row in payload['source_inputs'])
        ids = [row['id'] for row in payload['source_inputs']]
        return {'input_ids':ids[:-1] if len(seen)==1 else ids}

    monkeypatch.setattr(provider,'request_json',choose)
    prior = ask(HOURS,ask(OPEN))
    updated = ask(SENSITIVITY,prior,use_llm=True,config=object())
    assert 'validation_feedback' in seen[1]
    assert updated['extraction']['interpreter']=='compatible_llm'
    assert set(updated['extraction']['applied_fields'])=={'compliance','after_compliance','extra_km'}
    monkeypatch.setattr(provider,'request_json',lambda *args,**kwargs: {'input_ids':[]})
    held = ask(SHARES,updated,use_llm=True,config=object())
    assert held['fields']==updated['fields'] and held['result'] is None
    assert held['history'][-1]['result']==updated['result']
    assert held['extraction']['interpreter']=='llm_rejected'

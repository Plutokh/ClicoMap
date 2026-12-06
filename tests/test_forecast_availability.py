import json

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.grounded_reply import applied_ai_inputs
from clicomap.data_access.forecast_implementation import load_traces, trace_for
from clicomap.data_access.paths import DataPaths
from clicomap.data_access.pm_outlook import load_outlook
from clicomap.reporting.calculation_record import build
from clicomap.reporting.conversation import exports
from clicomap.reporting.forecast_availability import ARCHIVE_TABLE, EVIDENCE_TABLE
from clicomap.reporting.forecast_outlook import from_tables
from clicomap.reporting.model_input_policy import rows


AREA='부산광역시 강서구'
POINT='부산 강서구 2026년 3월 5일 대상일의 PM2.5 전망과 실제 관측을 보여줘.'
OPEN='부산 강서구입니다. 항만 근로자 작업 조정에 전날 예보를 사용합니다. 예보 발표 당시 확정되지 않은 관측을 썼는지 확인할 방법이 있나요?'
RECEIPT_QUESTION='전남 여수시입니다. 관측이 늦게 입수되는 날을 따로 가정합니다. 자료가 도착한 시각이 적혀 있지 않을 때 검증할 수 있는 범위를 알려주세요.'
DELAY_SCORES='전남 여수시입니다. 관측이 늦게 입수되는 날을 따로 가정합니다. 입수 시점이 다른 예측의 오차와 구간 점수를 한 표에서 보고 싶어요.'
DAY='2026년 3월 5일 대상일입니다.'
OBS='관측 집계일은 2026년 3월 3일입니다.'
TIMES='예보 발표 2026-03-04 09:00 KST, 잠정 관측 입수 2026-03-04 08:45 KST, 확정 관측 입수 2026-03-04 10:30 KST.'
SAME='확정 관측 입수 시각을 2026-03-04 00:00 UTC로 바꿔줘.'
LATER_OBS='관측 집계일은 2026년 3월 4일입니다.'
OUTSIDE='2025년 2월 10일 대상일입니다.'
RESOURCES=dict(regions=[dict(code=code,name=name) for code,name in
                       (('26440',AREA),('11500','서울특별시 강서구'),('46130','전라남도 여수시'))])


def talk(*turns, **options):
    state=None
    for turn in turns:
        state=respond(state,turn,RESOURCES,today='2026-11-19',**options)
    return state


def test_archived_input_is_not_a_timestamp_or_the_scoring_observation():
    first=talk(OPEN)
    assert first['route']=='forecast_availability' and first['fields']['region']['code']=='26440'
    assert '대상일' in first['clarification']['prompt']
    state=talk(OPEN,DAY)
    result=state['result']
    archive=result['document']['archive']
    assert archive['state']=='matched' and archive['versions_verified'] is False
    assert archive['cutoff']=='2026-03-04'
    assert archive['protocol_version'] in result['tables'][EVIDENCE_TABLE][0]['확인 범위']
    assert [archive[key] for key in ('prior','center','observed')]==pytest.approx([8.65277778,17.91017182,11.25138026])
    assert '당시 사용 가능 여부를 확인할 수 없습니다' in result['summary']
    assert result['tables'][ARCHIVE_TABLE][2]['역할']=='대상일 관측 · 평가용'
    inputs,equations,outputs=build(result)
    assert '2026-03-05 − 1일 = 2026-03-04'==equations[0].expression
    assert any('평가용' in cell.label for cell in outputs)
    validate_result(json.loads(exports(result)['json']))


def test_followup_checks_clocks_without_changing_point_forecast():
    initial=talk(OPEN,DAY,OBS,TIMES)
    snapshot=initial['result']['document']['archive']
    work=initial['result']['document']['work']
    assert work['actual_use_verified'] is False and work['issue_before_observation_end'] is False
    assert [row['minutes'] for row in work['comparisons']]==[-15,90]
    assert [row['available_by_issue'] for row in work['comparisons']]==[True,False]
    equations=build(initial['result'])[1]
    assert equations[0].expression.endswith('= -15분') and equations[1].expression.endswith('= +90분')
    amended=talk(OPEN,DAY,OBS,TIMES,SAME,LATER_OBS)
    doc=amended['result']['document']
    assert doc['archive']==snapshot and doc['work']['issue_before_observation_end'] is True
    assert [row['minutes'] for row in doc['work']['comparisons']]==[-15,0]
    assert [row['before_observation_end'] for row in doc['work']['comparisons']]==[True,True]
    assert '완결 일평균은 사용할 수 없습니다' in amended['result']['summary']
    cleared=talk(OPEN,DAY,OBS,TIMES,OUTSIDE)
    assert cleared['result']['document']['archive']['state']=='no_matching_row'
    assert 'times' not in cleared['fields'] and 'observation_date' not in cleared['fields']


def test_late_data_without_a_timestamp_and_ambiguous_district():
    other=talk(RECEIPT_QUESTION)
    assert other['route']=='forecast_availability' and other['fields']['region']['code']=='46130'
    assert other['result'] is None and '입수 시각이 필요합니다' in other['messages'][-1]['content']
    unclear=talk('예보 발표 당시 관측을 쓸 수 있었는지 검토하고 싶어요.','강서구')
    assert unclear['result'] is None and '시도와 시군구' in unclear['clarification']['prompt']
    assert talk('예보 발표 당시 관측을 쓸 수 있었는지 검토하고 싶어요.','강서구','부산 강서구',DAY)['result']['document']['archive']['region']=='26440'
    assert talk('울산 남구 보일러 설치비가 궁금해요.')['route']!='forecast_availability'


def test_delay_scores_and_archive_audit_have_different_routes():
    current=talk(DELAY_SCORES)
    assert current['route']=='forecast' and current['forecast_context']['topic']=='review'
    assert '전날' in current['messages'][-1]['content'] and '이틀 전' in current['messages'][-1]['content']
    assert talk(POINT,'예보 발표 시각과 당시 관측 자료를 확인할 수 있나요?')['result']['document']['archive']['target_date']=='2026-03-05'
    assert talk('부산 강서구 2025년 1월부터 3월까지 고농도 예측 정확도를 검토합니다. 같은 자료 공개 시점을 유지할 수 있나요?')['route']=='forecast'


@pytest.mark.parametrize(('wording','message'),[
    ('예보 발표 2026-03-04 09:00 PST','시간대를 KST'),
    ('예보 발표 09:00','시각의 날짜'),
    ('예보 발표 2026-03-04','날의 시·분'),
    ('예보 발표 2026-03-04 09:00, 잠정 관측 입수 2026-03-04 11:00, 확정 관측 입수 2026-03-04 10:00','잠정 입수가 확정 입수보다 늦습니다'),
])
def test_does_not_guess_conflicting_or_incomplete_times(wording,message):
    state=talk(OPEN,DAY,wording)
    assert state['result'] is None and message in state['clarification']['prompt']
    assert state['fields']['target_date']=='2026-03-05' and 'times' not in state['fields']


def test_live_input_boundary_uses_only_accepted_original_spans(monkeypatch):
    from clicomap.assistant import forecast_availability_question

    calls=[]

    def approve(question,candidates,instructions,config):
        assert config==object_for_connection and all(item['quote'] in question for item in candidates)
        calls.append([item['key'] for item in candidates])
        return candidates

    object_for_connection=object()
    monkeypatch.setattr(forecast_availability_question,'select',approve)
    state=talk(OPEN,DAY,OBS,TIMES,use_llm=True,config=object_for_connection)
    assert calls==[['region'],['target_date'],['observation_date'],['issued_at','preliminary_at','final_at']]
    assert applied_ai_inputs(state)==3 and 'ai_reply' not in state

    def reject(*args):
        raise provider.ProviderError('schema_mismatch')

    monkeypatch.setattr(forecast_availability_question,'select',reject)
    failed=respond(state,SAME,RESOURCES,use_llm=True,config=object_for_connection,today='2026-11-19')
    assert failed['result'] is None and failed['fields']==state['fields']
    assert failed['history'][-1]['result']['seal']==state['result']['seal']
    assert failed['extraction']['failure_code']=='schema_mismatch'


def test_point_input_policy_uses_frozen_feature_values_and_separate_scoring():
    paths=DataPaths.from_environment()
    frame, observations, evaluation=load_outlook(paths)
    point=from_tables(frame,observations,evaluation,'26440',AREA,'2026-03-05',POINT)
    record=frame.loc[frame.region.eq('26440') & frame.date.eq('2026-03-05')].iloc[0]
    traces=load_traces(paths,evaluation['files'],evaluation['inputs']['selection_sha256'])
    trace=trace_for(traces,'26440','2026-03-05',center=record.center,upper=record.hybrid_upper)
    entries={row['입력·변수']:row for row in rows(point,forecast_record=record,forecast_trace=trace,evaluation=evaluation)}
    assert entries['마지막 입력 관측']['현재 적용']=='2026-03-04 · 8.65278 µg/m³'
    assert entries['대상일 관측']['처리 방식']=='사후 평가에만 사용'
    assert f"{len(trace['filled_features'])}개" in entries['특성 결측']['현재 적용']
    assert '직전 96일' in entries['예측구간의 분위수']['현재 적용']
    assert '중심값은 그대로' in entries['예측구간의 분위수']['어디에 작용하나']
    assert '실행 원장 필요'==entries['발표·입수 시각']['처리 방식']
    assert len(build(point,forecast_record=record,forecast_trace=trace)[0])==6

    missing=frame.loc[frame.region.eq('11110') & frame.date.eq('2026-02-12')].iloc[0]
    another=from_tables(frame,observations,evaluation,'11110','서울특별시 종로구','2026-02-12','2월 12일 전망')
    applied=trace_for(traces,'11110','2026-02-12',center=missing.center,upper=missing.hybrid_upper)
    assert applied['features']['pm_lag_2'] is None
    assert applied['filled_features']['pm_lag_2']==pytest.approx(17.97916667)
    entries={row['입력·변수']:row for row in rows(another,forecast_record=missing,forecast_trace=applied,evaluation=evaluation)}
    assert entries['특성 결측']['처리 방식']=='학습 중앙값 사용'
    assert 'pm_lag_2 → 17.97917' in entries['특성 결측']['현재 적용']

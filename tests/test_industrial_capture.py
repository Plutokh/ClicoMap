"""Trace scope, provenance and changes for serial industrial dust controls."""

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist
from clicomap.planning.industrial_capture import MATCHED, PROPORTIONAL, SAME, split
from clicomap.reporting.calculation_record import build
from clicomap.reporting.conversation import exports
from clicomap.reporting.industrial_capture import summary_columns
from clicomap.reporting.model_implementation import method_for


REGIONS = [{'code':'47111','name':'경상북도 포항시 남구'},{'code':'47113','name':'경상북도 포항시 북구'}]
INTRO = '경북 포항시입니다. 제철소 원료 이송구에 후드와 집진기를 함께 설치하려고 합니다. '
DESIGN = INTRO+'후드만 먼저 고치는 경우와 둘을 동시에 바꾸는 경우를 나눠주세요.'
SOURCE_NOTE = '80%는 현장 실측값이 아니라 설계값이에요.'
INPUTS = ('PM10, 기준 방지 전 먼지 발생량 1톤/년, 개선 후드 포집률 92%, '
          '기존 집진기 제거율 80%, 개선 집진기 제거율 95%.')
CHANGE = INTRO+'이송 물량은 15% 늘지만 후드 포집률을 80%에서 92%로 높이면 순배출은 어느 쪽으로 움직이나요?'
MONITOR = INTRO+'집진기 전후 농도만 재면 포집되지 않고 밖으로 새는 먼지도 파악되나요?'
FLOW = ('집진기 입구 농도 90mg/Sm³, 집진기 출구 농도 18mg/Sm³, '
        '집진기 입구 유량 20,000Sm³/h, 집진기 출구 유량 25,000Sm³/h.')


def ask(*questions,state=None,**options):
    for question in questions:
        state = respond(state,question,{'regions':REGIONS},today='2026-12-02',**options)
        assert state['route']=='industrial_capture'
        if state.get('result'):
            validate_result(state['result'])
    return state


def work(state):
    return state['result']['document']['work']


def test_source_only_reply_reuses_saved_number_after_one_field_confirmation():
    waiting = ask(DESIGN,SOURCE_NOTE)
    assert waiting['pending_recheck']['keys']==['basis_field']
    assert 'base_capture' not in waiting['fields'] and 'base_filter' not in waiting['fields']
    named = ask('기준 후드 포집률',state=waiting)
    assert named['fields']['base_capture']==80 and named['fields']['basis_base_capture']=='설계값'
    assert named['fields'].get('base_filter') is None
    completed = ask(INPUTS,SAME,state=named)
    assert 'pending_recheck' not in completed
    expected = [360,264,126]
    assert [side['residual'] for side in work(completed)['scenarios'].values()]==pytest.approx(expected)
    applied, equations, outputs = summary_columns(completed['result'],build(completed['result']))
    assert [r.label for r in applied]==[r.label for r in equations]==[r.label for r in outputs]
    assert '80% (설계값)' in applied[0].expression
    assert equations[2].expression=='1,000 × (1 − 92%) + 1,000 × 92% × (1 − 95%) = 126 kg/년'
    assert outputs[2].expression=='126 kg/년'
    assert 'epa.gov' in exports(completed['result'])['html']
    assert next(status for field,_,status in checklist(completed,REGIONS) if field.key=='base_capture')=='설계값'
    assert len(completed['result']['document']['flow_chart'])==9
    changed = ask('기준 후드 포집률 85%.',state=completed)
    assert 'basis_base_capture' not in changed['fields']
    assert changed['fields']['alt_capture']==92


def test_adding_throughput_only_changes_policy_generation_after_confirmation():
    pending = ask(CHANGE)
    assert work(pending)['threshold']['crossing']==pytest.approx(58.13953488)
    assert '조건이라면' in pending['result']['summary'] and not work(pending)['scenarios']
    baseline = ask('기준 PM10 발생량 1,000kg/년, 기존 집진기 제거율 90%.',state=pending)
    assert baseline['pending_recheck']['keys']==['mass_basis']
    ready = ask(PROPORTIONAL,state=baseline)
    assert work(ready)['scenarios']['hood']['generated']==pytest.approx(1150)
    assert work(ready)['scenarios']['hood']['residual']==pytest.approx(197.8)
    edit = ask('이송 물량이 20%로 증가합니다.',state=ready)
    assert edit['fields']['base_capture']==80 and edit['fields']['alt_capture']==92
    assert edit['fields']['growth']==20
    assert work(edit)['scenarios']['hood']['generated']==pytest.approx(1200)
    assert work(edit)['scenarios']['hood']['residual']==pytest.approx(206.4)
    withdrawal = ask('원료 톤당 먼지 발생량은 동일하지 않아요.',state=edit)
    assert withdrawal['pending_recheck']['keys']==['mass_basis'] and 'hood' not in work(withdrawal)['scenarios']
    direct = ask('대안 방지 전 먼지 발생량 1,200kg/년.',state=ready)
    assert 'mass_basis' not in direct['fields'] and 'threshold' not in work(direct)
    assert work(direct)['scenarios']['hood']['residual']==pytest.approx(206.4)


def test_concentration_requires_same_scope_and_uses_each_sides_flow():
    initial = ask(MONITOR)
    assert '미포집 경로는' in initial['result']['summary']
    unpaired = ask(FLOW,state=initial)
    assert unpaired['pending_recheck']['keys']==['matched'] and not work(unpaired)
    measured = ask(MATCHED,state=unpaired)
    assert method_for(measured['result'])=='industrial_capture_measurement'
    assert work(measured)==pytest.approx(dict(inlet=1.8,outlet=.45,efficiency=75))
    assert '미포집 경로는' in measured['result']['summary']
    different = ask('출구는 습식 기준이라 같은 입경·동시간·건조 표준 조건이 아닙니다.',state=measured)
    assert different['pending_recheck']['keys']==['matched'] and not work(different)
    amended = ask('집진기 출구 유량 20,000Sm³/h.',state=measured)
    assert amended['pending_recheck']['keys']==['matched'] and not work(amended)
    assert work(ask(MATCHED,state=amended))['efficiency']==pytest.approx(80)


@pytest.mark.parametrize('capture,efficiency',[(0,100),(100,0),(100,100),(78,96)])
def test_mass_conserves_at_edge_efficiencies(capture,efficiency):
    out = split(1000,capture,efficiency)
    assert out['uncaptured']+out['collected']+out['outlet']==pytest.approx(1000)
    assert out['residual']==pytest.approx(1000-out['collected'])


def test_new_industrial_site_uses_the_same_balance_and_grounded_roles(monkeypatch):
    from clicomap.assistant import provider

    calls = []
    text = ('시멘트 공장 컨베이어 원료 이송구에서 후드와 집진기를 함께 비교해줘. '
            '기준 PM2.5 발생량 400kg/년, 대안 PM2.5 발생량 500kg/년, '
            '기준 후드 포집률 70%, 개선 후드 포집률 90%, 기존 집진기 제거율 80%.')

    def confirm(_instruction,payload,_schema,**options):
        calls.extend(payload['source_inputs'])
        assert all(row['quote'] in text for row in calls)
        return {'input_ids':[row['id'] for row in calls]}

    monkeypatch.setattr(provider,'request_json',confirm)
    state = ask(text,use_llm=True,config=object())
    assert state['extraction']['interpreter']=='compatible_llm'
    assert {'base_g','alt_g','base_capture','alt_capture','base_filter','species'}<=set(state['extraction']['applied_fields'])
    assert work(state)['scenarios']['baseline']['residual']==pytest.approx(176)
    assert work(state)['scenarios']['hood']['residual']==pytest.approx(140)

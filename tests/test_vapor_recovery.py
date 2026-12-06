"""Dialog, mass balance, and route-specific proof for storage tank VOC."""

from copy import deepcopy

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.planning.vapor_recovery import MEASURED, PROPORTIONAL
from clicomap.reporting.calculation_record import build
from clicomap.reporting.conversation import exports
from clicomap.reporting.model_implementation import method_for
from clicomap.reporting.vapor_recovery import summary_columns


REGIONS = [{'code':'46130','name':'전라남도 여수시'},{'code':'46230','name':'전라남도 광양시'}]
INTRO = '전남 여수시입니다. 탱크 증기 회수설비가 있고 야간에는 우회 배관을 쓰는 공장이 있습니다. '
FAULT = INTRO+'연간 40일만 증기 회수 장치가 고장 난다면 방출량이 얼마나 달라져요?'
INPUTS = '연간 평가일수 365일, 정상일 회수 전 VOC 발생량 100kg/일, 정상일 전체 회수율 90%, 고장일 전체 회수율 0%.'
ACTIVITY = '고장일에는 생산량도 평소의 절반이에요.'
DESIGN = INTRO+'우회 배관을 닫는 안과 회수설비를 증설하는 안 중 먼저 검토할 것은 뭔가요?'
DESIGN_VALUES = ('연간 회수 전 VOC 발생량 10,000kg/년, 전체 발생량 중 야간 VOC 비중 40%, '
                 '기존 주간 전체 회수율 90%, 기존 야간 전체 회수율 0%, 우회 해소안 야간 전체 회수율 85%, '
                 '증설안 주간 전체 회수율 95%, 증설안 야간 전체 회수율 70%.')


def ask(*turns,state=None,**options):
    for text in turns:
        state = respond(state,text,{'regions':REGIONS},today='2026-12-02',**options)
        assert state['route']=='vapor_recovery'
    return state


def work(state):
    validate_result(state['result'])
    return state['result']['document']['work']


def test_why_outage_release_increased_even_though_output_fell():
    pending = ask(FAULT,INPUTS,ACTIVITY)
    assert pending['fields']['activity_pct']==50
    assert pending['pending_recheck']['keys']==['fault_basis']
    assert 'actual' not in work(pending)
    final = ask(PROPORTIONAL,state=pending)
    result = final['result']
    values = work(final)
    assert values['actual']==pytest.approx(5250)
    assert values['planned']==pytest.approx(3650)
    assert values['recovery_effect']==pytest.approx(1800)
    assert values['activity_effect']==pytest.approx(-200)
    assert values['difference']==pytest.approx(values['actual']-values['planned'])
    assert any(row['basis']=='사용자가 선택한 생산량 비례 가정' for row in result['inputs'])
    applied,equations,outputs = summary_columns(result,build(result))
    assert [row.label for row in applied]==[row.label for row in equations]==[row.label for row in outputs]
    assert equations[2].expression=='5,250 − 3,650 = 1,600 kg/년'
    assert equations[3].expression=='40 × 50 × (90% − 0%) = 1,800 kg/년'
    assert equations[4].expression=='40 × (50 − 100) × (1 − 90%) = -200 kg/년'
    assert 'epa.gov' in exports(result)['html']
    changed = ask('고장일수를 20일로 바꿔줘.',state=final)
    assert changed['fields']=={**final['fields'],'fault_days':20}
    assert work(changed)['difference']==pytest.approx(800)
    assert changed['history'][-1]['result']==result


def test_direct_mass_replaces_proportional_estimate_and_never_assumes_full_failure():
    pending = ask(FAULT,INPUTS,ACTIVITY)
    direct = ask(MEASURED,'고장일 회수 전 VOC 발생량 25kg/일.',state=pending)
    assert work(direct)['difference']==pytest.approx(600)
    assert work(direct)['fault_basis']=='사용자 입력'
    assert direct['fields']['activity_pct']==50
    signed = ask('고장일 전체 회수율 70%.',state=direct)
    assert work(signed)['difference']==pytest.approx(-100)
    scaled = ask('고장일 일평균 VOC 발생량 0.025톤/일입니다.',state=signed)
    assert scaled['fields']['fault_g']==25 and work(scaled)==work(signed)
    unknown = ask(FAULT,INPUTS.rsplit(',',1)[0]+'.','고장일 회수 전 VOC 발생량 25kg/일.')
    assert unknown['pending_recheck']['keys']==['fault_eta']
    zero = ask('고장일수 0일.',state=unknown)
    assert not zero.get('pending_recheck') and work(zero)['difference']==0
    invalid = ask('고장일수 40~50일.',state=direct)
    assert invalid['result']==direct['result'] and invalid['fields']==direct['fields']
    invalid = ask('고장일수 366일.',state=direct)
    assert invalid['result']==direct['result'] and '평가일수를 넘을 수' in invalid['clarification']['prompt']


def test_design_and_finance_keep_separate_values_when_purpose_changes():
    design = ask(DESIGN,DESIGN_VALUES)
    assert method_for(design['result'])=='vapor_recovery_options'
    assert [work(design)[key] for key in ('baseline','closure','expansion')]==pytest.approx([4600,1200,1500])
    pending = ask(ACTIVITY,state=design)
    assert pending['fields']['activity_pct']==50 and pending['fields']['night_pct']==40
    result = ask(FAULT,INPUTS,PROPORTIONAL,'회수된 용제 판매와 설비 운영비가 각각 어디에 반영되는지 보여주세요.',
                 '회수 VOC 중 판매 가능 비율 80%, 회수 용제 판매단가 500원/kg, 연간 설비 운영비 700만원/년.',
                 state=pending)
    assert work(result)['recovered']==pytest.approx(29250)
    assert work(result)['revenue']==pytest.approx(11_700_000)
    assert work(result)['net_operation']==pytest.approx(4_700_000)
    assert summary_columns(result['result'],build(result['result']))[2][0].label=='회수 용제 판매수입'
    again = ask('우회 해소안과 증설안을 다시 비교해줘.',state=result)
    assert work(again)==work(design)


def test_checklist_values_are_editable_and_provider_rejection_preserves_prior_ledger(monkeypatch):
    from clicomap.assistant import provider

    prior = ask(FAULT,INPUTS,ACTIVITY,PROPORTIONAL)
    text = to_question(checklist(prior,REGIONS),{'fault_days':15,'fault_eta':20})
    received = []

    def confirmed(_instructions, payload, _schema, **_options):
        rows = payload['source_inputs']
        assert all(row['quote'] in text for row in rows)
        received.extend(row['key'] for row in rows)
        return {'input_ids':[row['id'] for row in rows]}

    monkeypatch.setattr(provider,'request_json',confirmed)
    current = ask(text,state=prior,use_llm=True,config=object())
    assert set(received)=={'fault_days','fault_eta'}
    assert current['extraction']['interpreter']=='compatible_llm'
    assert work(current)['difference']==pytest.approx(450)

    def rejected(*_args,**_options):
        return {'input_ids':[]}

    monkeypatch.setattr(provider,'request_json',rejected)
    unchanged = ask('고장일수 25일.',state=current,use_llm=True,config=object())
    assert unchanged['extraction']['interpreter']=='llm_rejected'
    assert unchanged['fields']==current['fields'] and unchanged['result']==current['result']
    broken = deepcopy(current['result'])
    broken['document']['work']['actual']=100
    with pytest.raises(ValueError):
        validate_result(broken)

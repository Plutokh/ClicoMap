import json

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.calculation_record import build
from clicomap.reporting.conversation import exports
from clicomap.reporting.voc_sensitivity import CARBON_CHOICE, DUST_CHOICE, RCO_CHOICE, RELEASE_CHOICE, RTO_CHOICE, assess


QUESTION = '인천 남동구 도장시설 VOC에서 용제 함량과 집진시설 제거율 중 어느 값이 결과를 더 좌우하는지 보여주세요.'
DEVICE = '활성탄 흡착장치예요.'
MATERIAL = '연간 도료 사용량 10,000L, 기준 VOC 함유량 300g/L입니다.'
CONTROL = 'VOC 포집률 80%, 배출량 기준 가동분율 90%입니다.'
CHANGE = '장치 자체 VOC 제거율 80%, 대안 VOC 함유량 250g/L, 대안 장치 자체 VOC 제거율 90%입니다.'
REGIONS = [{'code':'28200','name':'인천광역시 남동구'},{'code':'28260','name':'인천광역시 서구'}]


def ask(question,state=None,**kwargs):
    return respond(state,question,{'regions':REGIONS},today='2026-11-21',**kwargs)


def continue_after_material():
    return ask(MATERIAL,ask(DEVICE,ask(QUESTION)))


def ready_for_efficiency():
    return ask(CONTROL,ask(RELEASE_CHOICE,continue_after_material()))


def test_confirms_device_scope_and_keeps_input_result_and_equations_synchronized():
    ambiguous = ask(QUESTION)
    assert ambiguous['route']=='voc_sensitivity' and ambiguous['pending_recheck']['keys']==['device']
    assert build(ambiguous['result'])[2][0].label=='추가 입력'
    material = continue_after_material()
    assert material['clarification']['choices']==[RELEASE_CHOICE]
    full = ask(CHANGE,ready_for_efficiency())
    assert full['fields']['place']['code']=='28200'
    assert full['result']['document']['work']['mass']==pytest.approx(1272)
    assert full['result']['document']['work']['content_effect']==pytest.approx(212)
    assert full['result']['document']['work']['device_effect']==pytest.approx(216)
    assert '4kg/년 더 적습니다' in full['result']['summary']
    validate_result(json.loads(json.dumps(full['result'])))
    panels = build(full['result'])
    assert any('3,000 × (1 − 80% × 80% × 90%) = 1,272' in row.expression for row in panels[1])
    assert [row.expression for row in panels[2]]==['1,272 kg/년','212 kg/년','216 kg/년']
    update = ask('공기배출분율을 85%로 바꿔줘.',full)
    assert 'release_ref' not in update['fields'] and update['fields']['capture_pct']==80
    assert update['result']['document']['work']['mass']==pytest.approx(1081.2)
    region = ask('인천 서구입니다.',full)
    assert region['fields']['place']['code']=='28260' and 'volume_l' not in region['fields']


def test_references_are_opt_in_dust_does_not_receive_gas_efficiency():
    state=ready_for_efficiency()
    assert state['clarification']['choices']==[CARBON_CHOICE]
    reference=ask(CARBON_CHOICE,state)
    assert reference['result']['document']['work']['carbon_range']==pytest.approx([861.6,948])
    assert '영향이 더 큽니다' in reference['result']['summary']
    assert reference['result']['document']['work'].get('mass') is None
    assert 'final_carbonadsorberschapter' in exports(reference['result'])['html']
    flags={spec.key:label for spec,_,label in checklist(reference,REGIONS)}
    assert '공개 산정법' in flags['release_pct'] and '95~99%' in flags['efficiency_pct']
    site = ask('공개 참고값은 빼고 현장 실측만 쓸게요.',reference)
    assert site['pending_recheck']['keys']==['release_pct'] and not site['fields']['carbon_ref']
    dust = ask(RELEASE_CHOICE,ask(MATERIAL,ask(DUST_CHOICE,ask(QUESTION))))
    assert dust['result']['document']['work']['mass']==3000
    assert dust.get('pending_recheck') is None
    rejected = ask('장치 자체 VOC 제거율은 80%요.',dust)
    assert '입자 집진율' in rejected['clarification']['prompt'] and rejected['result']==dust['result']


def test_checklist_and_followup_use_the_same_units_and_keep_rejected_edits_separate():
    state=ready_for_efficiency()
    question=to_question(checklist(state,REGIONS),dict(efficiency_pct=80,alternative_content=250,alternative_efficiency=90))
    full=ask(question,state)
    assert full['result']['document']['work']['device_effect']==pytest.approx(216)
    invalid=ask('연간 도료 사용량 1,000L/월입니다.',full)
    assert invalid['result']==full['result'] and invalid['fields']['volume_l']==10000
    invalid=ask('집진 제거율 95%를 적용해줘.',full)
    assert invalid['result']==full['result'] and invalid['fields']['efficiency_pct']==80
    invalid=ask('연간 도료 사용량 1,000L /월입니다.',full)
    assert invalid['result']==full['result'] and invalid['fields']['volume_l']==10000
    critical=assess(dict(device='gas',volume_l=100,content_g_l=100,release_pct=100,capture_pct=100,online_pct=100,efficiency_pct=50))
    assert critical['elasticity']==1
    zero=assess(dict(device='gas',volume_l=100,content_g_l=100,release_pct=100,capture_pct=100,online_pct=100,efficiency_pct=100))
    assert zero['mass']==0 and 'elasticity' not in zero


@pytest.mark.parametrize('device,label,choice,minimum,upper',[
    ('rto','축열식 열산화장치(RTO)',RTO_CHOICE,95,948.0),
    ('rco','축열식 촉매산화장치(RCO)',RCO_CHOICE,90,1056.0),
])
def test_regenerative_voc_reference_uses_device_specific_design_bounds_and_site_inputs(device,label,choice,minimum,upper):
    state = ask(CONTROL,ask(RELEASE_CHOICE,ask(MATERIAL,ask(label,ask(QUESTION)))))
    assert state['fields']['device'] == device
    assert state['pending_recheck']['keys'] == ['efficiency_pct']
    assert state['clarification']['choices'] == [choice]
    reference = ask('공개 설계 범위로 계산해줘',state)
    assert reference['fields'][device+'_ref'] is True
    result = reference['result']
    assert result['document']['work'][device+'_range'] == pytest.approx([861.6,upper])
    inputs, equations, outputs = build(result)
    assert any(f'{minimum}~99% · 공개 설계 참고' == row.expression for row in inputs)
    assert any(f'3,000 × [1 − 80% × ({minimum}~99%) × 90%] = 861.6~' in row.expression for row in equations)
    assert '861.6~' in outputs[-1].expression and 'P1008OH5.TXT' in exports(result)['html']
    reloaded = json.loads(exports(result)['json'])
    assert reloaded == result
    validate_result(reloaded)
    explicit = ask('장치 자체 VOC 제거율 80%로 바꿔줘.',reference)
    assert device+'_ref' not in explicit['fields']
    assert explicit['result']['document']['work']['mass'] == pytest.approx(1272)
    mismatch = ask(RCO_CHOICE if device=='rto' else RTO_CHOICE,state)
    assert mismatch['result'] == state['result'] and mismatch['pending_recheck']['keys'] == ['efficiency_pct']
    assert mismatch['clarification']['choices'] == [choice]
    site_only = ask('현장 실측자료만 쓸게요.',reference)
    assert not site_only['fields'][device+'_ref']
    assert device+'_range' not in site_only['result']['document']['work']


def test_design_reference_keeps_missing_capture_and_runtime_open():
    state = ask('인천 남동구 도장시설 RTO의 VOC 배출을 공개 설계값으로 계산해줘. '
                '연간 도료 사용량 10,000L, VOC 함유량 300g/L, 공기배출분율 100%.')
    assert state['route'] == 'voc_sensitivity'
    assert state['pending_recheck']['keys'] == ['capture_pct','online_pct']
    assert state['result']['document']['work'] == {'gross':3000}
    generic = ask(CONTROL,ask(RELEASE_CHOICE,ask(MATERIAL,ask('열산화장치입니다.',ask(QUESTION)))))
    assert generic['clarification']['choices'] == []

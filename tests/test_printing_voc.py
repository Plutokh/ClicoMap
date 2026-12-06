from copy import deepcopy
import json

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist
from clicomap.dashboard.policy_workbench import context_facts
from clicomap.data_access.voc import load_voc
from clicomap.reporting.calculation_record import build as calculation_record


INTRO='경기 안산시입니다. 인쇄소 세 곳이 잉크와 장비 세정제를 별도로 사용합니다. '
SINGLE=INTRO+'기존 잉크 700kg 질량 15%에서 9%로 바꾸면 잉크 함유 VOC가 얼마나 줄어요?'
JOINT=INTRO+'세정제 사용이 오히려 80kg 늘면 두 물질의 순변화는 얼마나 달라져요?'
LEDGERS=('세정제 기준 사용량 100kg, VOC 함유율은 전후 모두 60%. '
         '잉크 사용량은 전후 모두 700kg, 기준 함유율 15%, 대안 함유율 9%.')
AIR=('잉크 기준 공기방출분율 50%, 대안 공기방출분율 50%. '
     '세정제 기준 공기방출분율 90%, 대안 공기방출분율 90%.')
OBS='잉크 기준 실측 방출량 70kg, 대안 실측 방출량 40kg.'


@pytest.fixture
def resources():
    return dict(regions=[dict(code='41271',name='경기도 안산시 상록구'),dict(code='41273',name='경기도 안산시 단원구')],voc=load_voc())


def test_city_scope_and_follow_up_need_only_the_policy_usage(resources):
    state=respond(None,SINGLE,resources)
    assert state['fields']['place']=='경기도 안산시'
    assert state['clarification']['field']=='ink_policy_quantity'
    state=respond(state,'기준과 같아요.',resources)
    result=validate_result(json.loads(json.dumps(state['result'],sort_keys=True)))
    assert state['fields']['printing_site_count']==3
    assert context_facts(state,resources['regions'])
    assert state['clarification'] is None
    assert result['metrics'][0]['value']==42
    assert result['document']['work']['total']['contained_voc_change_kg'] is None
    assert '세정제' not in state['messages'][-1]['content'].split('공기방출량')[0]


def test_joint_changes_and_revision_stay_material_and_side_specific(resources):
    state=respond(None,JOINT,resources)
    assert state['clarification']['field']=='cleaner_base_quantity'
    state=respond(state,LEDGERS,resources)
    assert state['result']['metrics'][0]['value']==-6
    assert any(spec.key=='cleaner_policy_quantity' and value==180 and status.startswith('계산값')
               for spec,value,status in checklist(state,resources['regions']))
    state=respond(state,AIR,resources)
    result=validate_result(state['result'])
    assert [m['value'] for m in result['metrics']]==pytest.approx([-6,-22.2])
    inputs,formulas,outputs=calculation_record(result)
    assert [x.label for x in inputs]==[x.label for x in formulas]==[x.label for x in outputs]
    assert any('(100 + 80)' in x.expression for x in formulas)
    changed=respond(state,'세정제 대안 사용량 180kg에서 160kg으로 변경해줘.',resources)
    assert {k:v for k,v in changed['fields'].items() if k.startswith('ink_')}=={
        k:v for k,v in state['fields'].items() if k.startswith('ink_')}
    assert 'cleaner_delta' not in changed['fields']
    assert changed['result']['document']['work']['materials']['cleaner']['raw']['base']['quantity']==100
    assert [m['value'] for m in changed['result']['metrics']]==pytest.approx([6,-11.4])
    assert state['fields']['cleaner_delta']==80


def test_measured_emission_needs_comparable_boundaries(resources):
    state=respond(None,INTRO+'제품 성분표와 공기 방출 측정 결과를 어떤 역할로 사용하나요?',resources)
    assert '유량·가동시간' in state['messages'][-1]['content']
    assert state['clarification'] is None
    state=respond(state,OBS,resources)
    assert '같은 길이의 집계 기간' in state['clarification']['prompt']
    assert not state['result']['metrics']
    state=respond(state,'관측 범위가 동일합니다.',resources)
    assert [m['value'] for m in state['result']['metrics']]==[30]
    assert state['result']['document']['work']['materials']['ink']['balance']['contained_voc_change_kg'] is None
    state=respond(state,'관측 범위가 다릅니다.',resources)
    assert not state['result']['metrics']


def test_published_case_keeps_reference_out_of_local_inputs(resources):
    state=respond(None,INTRO+'잉크와 세정제의 기준과 대안을 두 행으로 나눠 보여주세요.',resources)
    result=state['result']
    assert [row['재료'] for row in result['tables']['재료별 기준과 대안']]==['잉크','세정제']
    assert not result['metrics']
    state=respond(state,'서울 인쇄 공개 사례를 보여주세요.',resources)
    assert state['fields']['place']=='경기도 안산시'
    assert not any(key.startswith(('ink_','cleaner_')) for key in state['fields'])
    report=state['result']['tables']['서울 공개 인쇄 산정'][0]
    assert report['공개 감축 추정(kg/년)']==71
    assert '대용' in report['자료 범위']


def test_mixed_units_and_range_do_not_guess_a_numeric_value(resources):
    state=respond(None,INTRO+'잉크 기준 사용량 100L, 기준 함유율 20%, 대안 사용량 60kg, 대안 함유율 20%.',resources)
    assert state['clarification']['field']=='ink_base_density'
    state=respond(state,'1.2g/cm³입니다.',resources)
    assert state['result']['metrics'][0]['value']==12
    previous=deepcopy(state['result'])
    updated=respond(state,'잉크 대안 사용량 80~90kg으로 바꿔 주세요.',resources)
    assert '값 하나' in updated['clarification']['prompt']
    assert updated['result']==previous


def test_provider_uses_literal_sources_and_rejection_does_not_alter_previous_result(resources,monkeypatch):
    def mock(prompt,payload,schema,**options):
        assert all(row['quote'] in payload['question'] for row in payload['source_inputs'])
        return dict(input_ids=[row['id'] for row in payload['source_inputs']])

    monkeypatch.setattr(provider,'request_json',mock)
    state=respond(None,SINGLE,resources,use_llm=True,config=object())
    assert state['interpreter']=='compatible_llm'
    state=respond(state,'잉크 사용량은 전후 모두 700kg입니다.',resources,use_llm=True,config=object())
    assert state['interpreter']=='compatible_llm'
    result=deepcopy(state['result'])
    monkeypatch.setattr(provider,'request_json',lambda *a,**kw:dict(input_ids=['unknown']))
    revised=respond(state,'잉크 대안 사용량 500kg으로 바꿔주세요.',resources,use_llm=True,config=object())
    assert revised['interpreter']=='llm_rejected'
    assert revised['result']==result
    assert revised['fields']==state['fields']


def test_relative_edit_and_clarification_survive_an_unrelated_turn(resources,monkeypatch):
    sent=[]

    def mock(prompt,payload,schema,**options):
        assert all(row['quote'] in payload['question'] for row in payload['source_inputs'])
        sent.append(payload)
        return dict(input_ids=[row['id'] for row in payload['source_inputs']])

    monkeypatch.setattr(provider,'request_json',mock)
    state=respond(None,JOINT,resources)
    state=respond(state,LEDGERS,resources)
    state=respond(state,'잉크 대안 사용량을 10% 줄여줘.',resources,use_llm=True,config=object())
    assert state['interpreter']=='compatible_llm'
    assert state['fields']['ink_policy_quantity']==630
    source='대안 사용량만 120kg으로 바꿔주세요.'
    waiting=respond(state,source,resources,use_llm=True,config=object())
    assert waiting['clarification']['choices']==['잉크 대안 사용량(kg)','세정제 대안 사용량(kg)']
    assert waiting['fields']==state['fields']
    assert len(sent)==1
    waiting=respond(waiting,'오늘 점심 추천해줘.',resources,use_llm=True,config=object())
    assert '분석 범위 밖' in waiting['messages'][-1]['content']
    assert waiting['fields']==state['fields']
    result=respond(waiting,'세정제',resources,use_llm=True,config=object())
    assert sent[-1]['question']==source+'\n확인 답변: 세정제'
    assert '점심' not in sent[-1]['question']
    assert result['interpreter']=='compatible_llm'
    assert result['fields']['ink_policy_quantity']==630
    assert result['fields']['cleaner_policy_quantity']==120
    assert result['result']['metrics'][0]['value']==pytest.approx(36.3)

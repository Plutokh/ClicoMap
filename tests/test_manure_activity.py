"""Keep facility activity, mass basis and referenced coefficients inspectable."""

import json

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.manure_basis_intake import CHOICES
from clicomap.assistant.structured_retry import checklist
from clicomap.planning.manure_basis import REFERENCE
from clicomap.reporting.calculation_record import build
from clicomap.reporting.conversation import exports
from clicomap.reporting.model_implementation import method_for


REGIONS = [{'code':'44800','name':'충청남도 홍성군'}]
OPENING = '충남 홍성군 가축 분뇨의 습중량 하루 6톤을 기존 연 250일, 대안 연 300일 처리합니다. 돼지 슬러리의 처리량과 NH₃ 배출을 비교해주세요.'


def ask(text, state=None, **options):
    return respond(state,text,{'regions':REGIONS},today='2026-11-21',**options)


def test_live_records_hold_reference_and_user_inputs_in_separate_slots():
    initial = ask(OPENING)
    assert initial['result']['document']['manure']['rows'][0]['wet_kg'] == 1_500_000
    assert initial['result']['document']['manure']['rows'][0]['dry_kg'] is None
    assert CHOICES['육성비육돈'] in initial['clarification']['choices']
    referenced = ask(CHOICES['육성비육돈'],initial)
    check = {spec.key:(value,basis) for spec,value,basis in checklist(referenced,REGIONS)}
    assert check['moisture_pct']==(93.9,'공개 돼지 슬러리 대용값')
    complete = ask('NH3 배출계수는 건조톤당 2kg입니다.',referenced)
    result = json.loads(json.dumps(complete['result']))
    validate_result(result)
    rows = result['document']['manure']['rows']
    assert [row['nh3_kg'] for row in rows] == pytest.approx([183,219.6])
    assert method_for(result)=='manure_mass_basis'
    inputs,equations,outputs = build(result)
    assert any('93.9% · 국내 돼지 슬러리 대용값' in row.expression for row in inputs)
    assert any('109,800 ÷ 1,000 × 2 ≈ 219.6 kg/년' in row.expression for row in equations)
    assert outputs[-1].expression == '219.6 kg/년'
    assert REFERENCE['url'].split('&')[0] in exports(result)['html']

    revised = ask('총고형물 10%입니다.',complete)
    assert 'moisture_profile' not in revised['fields']
    assert revised['fields']['moisture_pct']==90 and revised['fields']['moisture_input']=='solids'
    assert [row['nh3_kg'] for row in revised['result']['document']['manure']['rows']] == pytest.approx([300,360])
    assert complete['result']['seal'] in {entry['result']['seal'] for entry in revised['history']}
    incompatible = ask('고액분리 후 소화액을 씁니다.',complete)
    assert 'moisture_profile' not in incompatible['fields'] and 'nh3_factor' not in incompatible['fields']
    assert all(row['nh3_kg'] is None for row in incompatible['result']['document']['manure']['rows'])


@pytest.mark.parametrize('question', [
    '홍성군 가축 분뇨 처리에 주말 운영을 추가해 연 300일 처리하면 암모니아 변화가 비례해요?',
    '충남 홍성군에서 주말 운영을 추가해 가축 분뇨를 연 300일 처리하면 암모니아 변화가 비례해요?',
])
def test_relative_days_can_be_known_before_absolute_quantity(question):
    pending = ask(question)
    assert pending['result'] is None and '기준의 연간 실제 가동일' in pending['clarification']['prompt']
    completed = ask('250일.',pending)
    assert completed['result']['document']['manure_ratio']['change']==pytest.approx(20)
    assert completed['result']['metrics'][0]['basis']=='일 처리량·수분·공정·계수 동일'
    assert build(completed['result'])[1][0].expression=='(300 ÷ 250 − 1) × 100'
    rejected = ask('새로 가동하는 날에는 공정이 다릅니다.',completed)
    assert rejected['result']==completed['result']
    assert '따로 확인' in rejected['clarification']['prompt']


def test_invalid_choice_preserves_calculation_revision_and_can_retry(monkeypatch):
    state = ask(OPENING)
    config = provider.connection('https://api.groq.com/openai/v1','test-model','test-key')
    calls=[]

    def wrong(instructions,payload,schema,**kwargs):
        calls.append(kwargs.get('config'))
        return {'choice_number': 1}

    monkeypatch.setattr(provider,'request_json',wrong)
    rejected = ask('두 번째로 해 주세요.',state,use_llm=True,config=config)
    assert calls and rejected['extraction']['interpreter']=='llm_rejected'
    assert rejected['result']==state['result'] and rejected['result_revision']==state['revision']
    assert rejected['view_request']=='대화'
    revised = ask('수분함량 90%.',rejected)
    assert revised['result']['document']['manure']['rows'][0]['dry_kg']==150_000

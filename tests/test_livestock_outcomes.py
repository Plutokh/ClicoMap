import pytest

from clicomap.assistant import compost_control_question, manure_storage_question, provider
from clicomap.assistant.conversation import respond
from clicomap.reporting.calculation_record import build as record
from test_compost_control import (DUCT, FACILITY, FINANCE, FINISHED, MASS, MOISTURE, PAIR, PERFORMANCE,
                                  REGIONS as COMPOST_REGIONS, REPRESENTATIVE, send as compost)
from test_manure_storage import HYD, INTERVAL, NUMBERS, PROCESS, REGIONS, STAGES, send as storage


def reply(state, wording, *, regions=REGIONS, config=None):
    return respond(state,wording,regions,today='2026-12-03',use_llm=config is not None,config=config)


@pytest.mark.parametrize(('wording','needs'),[
    ('이 정도면 주변 주민이 들이마시는 PM2.5 농도는 얼마나 낮아져?',('시행·미시행 대기모의',)),
    ('악취는 어떻게 돼?',('복합악취 측정',)),
    ('홍성군 어르신들의 건강편익도 알려줘.',('기저 발생률',)),
    ('이 지역 주민의 초미세먼지 노출만 봐줘. NH3가 PM2.5로 바뀐다고 치면 1:1로 환산해도 돼?',('시행·미시행 대기모의',)),
])
def test_endpoint_lookup_preserves_site_result_without_recomputing(wording, needs, monkeypatch):
    previous = storage(INTERVAL,HYD,NUMBERS)

    def must_not_run(*_args, **_kwargs):
        pytest.fail('A read-only request called the provider or emission calculation.')

    monkeypatch.setattr(provider,'request_json',must_not_run)
    monkeypatch.setattr(manure_storage_question,'assess',must_not_run)
    state = reply(previous,wording,config=object())
    assert state['route']==previous['route'] and state['fields']==previous['fields']
    assert state['history']==previous['history'] and state['result']==previous['result']
    assert state['extraction']['read_only'] and state['interpreter']=='local'
    assert state['messages'][-2]['content']==wording
    assert '37.88 kg NH₃/년' in state['messages'][-1]['content']
    assert all(term in state['messages'][-1]['content'] for term in needs)


def test_amendment_is_confirmed_before_model_and_separated_from_requested_ambient_effect(monkeypatch):
    previous = storage(INTERVAL,HYD,NUMBERS)
    calls = []
    accepted = True
    assess = manure_storage_question.assess

    def verify(_prompt,payload,_schema,**_kwargs):
        calls.append('verify')
        candidate, = payload['source_inputs']
        assert candidate['key']=='days_b' and candidate['value']==10
        assert '30%' not in payload['question'] and candidate['quote'] in payload['question']
        return {'input_ids':[candidate['id']] if accepted else []}

    def calculate(fields):
        calls.append('calculate')
        return assess(fields)

    monkeypatch.setattr(provider,'request_json',verify)
    monkeypatch.setattr(manure_storage_question,'assess',calculate)
    wording = '대안 반출 간격 10일. 주변 악취 저감률도 30%로 잡을 수 있을까?'
    state = reply(previous,wording,config=object())
    assert calls==['verify','calculate']
    assert state['interpreter']=='compatible_llm' and state['extraction']['applied_fields']=={'days_b':10}
    assert state['fields']=={**previous['fields'],'days_b':10}
    assert state['messages'][-2]['content']==wording and '복합악취 측정' in state['messages'][-1]['content']
    applied,formula,value = (column[0] for column in record(state['result']))
    assert '14일→10일' in applied.expression
    assert '51.9923584 − (69.0308454)' in formula.expression
    assert formula.analysis_value==value.expression=='-17.038487 kg NH₃/년'

    calls.clear()
    accepted = False
    rejected = reply(previous,wording,config=object())
    assert calls==['verify','verify'] and rejected['interpreter']=='llm_rejected'
    assert rejected['fields']==previous['fields'] and rejected['result']==previous['result']


@pytest.mark.parametrize(('wording','need'),[
    ('대안 반출 간격 10일 기준으로 주변 PM2.5 농도는 얼마나 줄어들어?','시행·미시행 대기모의'),
    ('PM2.5 농도는 대안 반출 간격을 10일로 바꾸면 얼마나 낮아져?','시행·미시행 대기모의'),
    ('마을 악취는 대안 반출 간격 10일일 때 얼마나 줄어들어?','복합악취 측정'),
])
def test_same_clause_input_keeps_original_grounded_span(wording,need):
    previous = storage(INTERVAL,HYD,NUMBERS)
    amended = reply(previous,wording)
    assert amended['fields']=={**previous['fields'],'days_b':10}
    assert amended['messages'][-2]['content']==wording
    assert need in amended['messages'][-1]['content']


@pytest.mark.parametrize('wording',[
    '대안 반출 간격 10일 말고 9일로 보면 PM2.5 농도 변화는?',
    '대안 반출 간격을 10일로 바꾸는 게 아니라 9일로 보면 PM2.5 농도 변화는?',
    'PM2.5 농도는 대안 반출 간격 10일 말고 9일로 보면 얼마나 달라져?',
    '대안 반출 간격 10일, 아니 9일로 수정해줘.',
])
def test_literal_correction_only_sends_the_final_value_to_the_provider(wording,monkeypatch):
    previous = storage(INTERVAL,HYD,NUMBERS)

    def choose(instructions,payload,_schema,**_kwargs):
        item, = payload['source_inputs']
        assert '정정한 값과 단위' in instructions
        assert item['key']=='days_b' and item['value']==9
        assert '10일' in item['quote'] and '9일' in item['quote'] and item['quote'] in wording
        return {'input_ids':[item['id']]}

    monkeypatch.setattr(provider,'request_json',choose)
    amended = reply(previous,wording,config=object())
    assert amended['interpreter']=='compatible_llm'
    assert amended['fields']=={**previous['fields'],'days_b':9}
    assert amended['messages'][-2]['content']==wording
    applied,formula,value = (column[0] for column in record(amended['result']))
    assert '14일→9일' in applied.expression
    assert '47.420938 − (69.0308454)' in formula.expression
    assert formula.analysis_value==value.expression=='-21.6099074 kg NH₃/년'
    if 'PM2.5' in wording:
        assert '시행·미시행 대기모의' in amended['messages'][-1]['content']


@pytest.mark.parametrize(('wording','answer','prompt_text'),[
    ('반출 간격 10일 말고 9일로 바꿔줘.','대안 반출 간격','어느 값을 바꿀까요'),
    ('대안 반출 간격 10일 말고 9일 또는 11일로 적용할까?','9일로요','정정값을 하나만'),
    ('대안 반출 간격 10일 말고 9시간으로 바꿔줘.','9일로요','단위를 확인'),
    ('대안 반출 간격을 10일로 바꾸는 게 아니라 9일 더 쓸까?','9일로요','정정값을 하나만'),
])
def test_ambiguous_correction_keeps_the_calculation_and_resumes_after_one_reply(wording,answer,prompt_text):
    previous = storage(INTERVAL,HYD,NUMBERS)
    pending = reply(previous,wording)
    assert pending['fields']==previous['fields'] and pending['result']==previous['result']
    assert prompt_text in pending['clarification']['prompt']
    finished = reply(pending,answer)
    assert finished['fields']=={**previous['fields'],'days_b':9}
    assert finished['result']['document']['trace']['arms']['days_b']['days']==9


def test_quantity_correction_handles_compost_units_and_retains_the_other_field():
    previous = compost(PERFORMANCE,MASS,FINISHED,MOISTURE,DUCT,PAIR,REPRESENTATIVE,FINANCE,FACILITY)
    wording = '세정탑 유입 NH3 농도를 30mg/m³가 아니라 40mg/m³로 정정해줘. 월 대표 가동시간은 그대로. 주민 건강편익도 알려줘.'
    changed = reply(previous,wording,regions=COMPOST_REGIONS)
    assert changed['fields']=={**previous['fields'],'in_c':40}
    assert changed['result']['document']['trace']['duct']['facility_kg']==69
    assert '기저 발생률' in changed['messages'][-1]['content']
    changed = reply(previous,'월 대표 가동시간 250시간/월 말고 300시간/월로 보고 주변 악취도 알려줘.',regions=COMPOST_REGIONS)
    assert changed['fields']=={**previous['fields'],'hours':300}
    assert changed['result']['document']['trace']['duct']['facility_kg']==43.5
    assert '복합악취 측정' in changed['messages'][-1]['content']


def test_excluded_effect_and_source_measurements_stay_in_their_model_scope(monkeypatch):
    previous = storage(INTERVAL,HYD,NUMBERS)
    amended = reply(previous,'악취 말고 대안 반출 간격을 9일로 바꿔줘.')
    assert amended['fields']['days_b']==9 and '복합악취 측정' not in amended['messages'][-1]['content']
    stages = storage(STAGES,HYD,PROCESS)
    amended = reply(stages,'PM2.5 농도는 그대로 두고 운반 TAN의 암모니아 손실 비율 7%로 다시 계산해줘.')
    assert amended['fields']['haul_loss']==7 and '시행·미시행 대기모의' not in amended['messages'][-1]['content']

    previous = compost(PERFORMANCE,MASS,FINISHED,MOISTURE,DUCT,PAIR,REPRESENTATIVE,FINANCE,FACILITY)
    queried = reply(previous,'이 시설이면 인근 마을에서 악취와 주민 건강편익도 계산할 수 있나요?',regions=COMPOST_REGIONS)
    assert queried['fields']==previous['fields'] and queried['result']==previous['result']
    assert '29.00 kg NH₃/월' in queried['messages'][-1]['content']
    assert all(term in queried['messages'][-1]['content'] for term in ('기저 발생률','복합악취 측정'))

    calls = []
    assess = compost_control_question.assess

    def verify(_prompt,payload,_schema,**_kwargs):
        calls.append('verify')
        candidate, = payload['source_inputs']
        assert (candidate['key'],candidate['value'])==('in_c',40)
        return {'input_ids':[candidate['id']]}

    def calculate(fields):
        calls.append('calculate')
        return assess(fields)

    monkeypatch.setattr(provider,'request_json',verify)
    monkeypatch.setattr(compost_control_question,'assess',calculate)
    amended = reply(previous,'악취 세정탑 유입 NH3 농도를 40mg/m³로 바꿔줘.',regions=COMPOST_REGIONS,config=object())
    assert calls==['verify','calculate'] and amended['interpreter']=='compatible_llm'
    assert amended['result']['document']['trace']['duct']['facility_kg']==69
    assert '복합악취 측정' not in amended['messages'][-1]['content']

from copy import deepcopy

import pytest

from clicomap.assistant.conversation import MODELS
from clicomap.assistant.grounded_reply import saved_result_projection
from clicomap.assistant.provider import Connection, ProviderError
from clicomap.reporting.calculation_record import build
from test_coating_oxidizer_conversation import GROSS,OPENING,_send
from test_voc_conversation_scenario import PAINT_BASIS,PAINT_QUESTION,QUESTION,ask


def _no_compute(*args,**kwargs):
    pytest.fail('Reading a recorded input must not run the calculator')


@pytest.fixture
def confirmed(monkeypatch):
    calls=[]

    def accept(_prompt,payload,_schema,**_):
        calls.append(payload)
        assert all(row['quote'] in payload['question'] for row in payload['source_inputs'])
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr('clicomap.assistant.provider.request_json',accept)
    return dict(config=Connection('https://api.groq.com/openai/v1','local-fixture','test'),use_llm=True),calls


def test_quote_reads_one_voc_operand_without_sending_its_saved_text_to_provider(confirmed,monkeypatch):
    options,calls=confirmed
    before=ask(None,QUESTION,**options)
    monkeypatch.setitem(MODELS,'voc',_no_compute)
    after=ask(before,'대안 사용량의 입력 원문을 보여줘.',**options)
    assert after['result']==before['result'] and after['fields']==before['fields']
    assert after['interpreter']=='compatible_llm' and after['extraction']['read_only']
    assert not after['extraction']['applied_fields'] and after['result_revision']==before['revision']
    text=after['messages'][-1]['content']
    assert '1,200 L' in text and '입력 원문 “1200L”' in text and '기준 용제 사용량' not in text
    assert '1200L' not in str(calls[-1])


def test_public_voc_input_cites_the_exact_test_report_and_keeps_the_effect_record(monkeypatch):
    before=ask(ask(None,PAINT_QUESTION),PAINT_BASIS)
    monkeypatch.setitem(MODELS,'voc',_no_compute)
    after=ask(before,'대안 VOC 함유량은 어느 공개자료에서 가져왔어?')
    assert after['result']==before['result'] and after['extraction']['read_only']
    text=after['messages'][-1]['content']
    assert '23 g/L' in text and '공개 시료 시험값을 현장에 대용' in text
    assert 'TAK-2024-052375' in text and 'kccworld.co.kr/techdoc/' in text
    assert 'TAK-2024-047080' not in text
    follow=ask(after,'그 원문도 보여줘.')
    assert follow['extraction']['read_only'] and 'TAK-2024-052375' in follow['messages'][-1]['content']


@pytest.mark.parametrize('wording',[
    '대안 도료의 함유량은 어떤 시험성적서 근거로 넣었어?',
    '대안 도료의 VOC 함유량 자료 출처 알려줘.',
    '대안 것의 함유량 출처를 보여줘.',
])
def test_source_question_attaches_separated_scope_to_the_right_paint(wording,monkeypatch):
    state=ask(ask(None,PAINT_QUESTION),PAINT_BASIS)
    monkeypatch.setitem(MODELS,'voc',_no_compute)
    answer=ask(state,wording)
    assert answer['extraction']['read_only'] and answer['result']==state['result']
    text=answer['messages'][-1]['content']
    assert 'TAK-2024-052375' in text and 'TAK-2024-047080' not in text


def test_ambiguous_input_lookup_asks_for_one_side_and_can_list_both(monkeypatch):
    before=ask(None,QUESTION)
    monkeypatch.setitem(MODELS,'voc',_no_compute)
    unclear=ask(before,'사용량의 출처를 알려줘.')
    assert unclear['result']==before['result'] and unclear['extraction']['read_only']
    assert all(label in unclear['messages'][-1]['content'] for label in ('기준 용제 사용량','대안 용제 사용량'))
    both=ask(unclear,'양쪽 사용량의 출처를 각각 보여줘.')
    assert both['result']==before['result'] and both['extraction']['read_only']
    assert '1,000 L' in both['messages'][-1]['content'] and '1,200 L' in both['messages'][-1]['content']


def test_archive_lookup_does_not_switch_the_active_oxidizer_input(confirmed,monkeypatch):
    options,_=confirmed
    saved=_send(_send(None,OPENING,**options),GROSS,**options)
    current=_send(saved,'포집률 85%로 바꿔주세요.',**options)
    monkeypatch.setattr('clicomap.assistant.coating_oxidizer_question.build',_no_compute)
    past=_send(current,f'계산 기록 #{saved["revision"]}의 포집률 입력 원문을 보여줘.',**options)
    assert current['fields']['capture_pct']==85 and past['fields']==current['fields']
    assert past['interpreter']=='compatible_llm' and past['extraction']['read_only']
    assert saved_result_projection(past)['result']==saved['result']
    assert '포집률 60%' in past['messages'][-1]['content'] and '85%' not in past['messages'][-1]['content']


def test_mixed_lookup_changes_only_the_explicit_input_and_shows_saved_arithmetic(confirmed):
    options,calls=confirmed
    before=ask(None,QUESTION+' 공기배출분율은 둘 다 80퍼센트',**options)
    question='기존 사용량 입력 원문을 보여주고 대안 사용량을 1500L로 바꿔줘.'
    after=ask(before,question,**options)
    assert after['result'] and after['interpreter']=='compatible_llm' and after['clarification'] is None
    assert after['fields']=={**before['fields'],'policy_quantity':1500}
    assert after['result']['document']['result']['conditional_air_voc_change_kg']==120
    assert '1500L' in calls[-1]['question'] and '입력 원문을' not in calls[-1]['question']
    assert '1,000 L' in after['messages'][-1]['content']
    inputs,steps,outputs=build(after['result'])
    assert any('1,500 L' in row.expression for row in inputs)
    assert any('1,500 × 100 ÷ 1,000' in row.expression for row in steps)
    assert any(row.expression=='120 kg' for row in outputs)


def test_missing_proof_is_not_invented_when_the_provider_fails(monkeypatch):
    state=ask(None,QUESTION)

    def timeout(*args,**kw):
        raise ProviderError('timeout')

    monkeypatch.setattr('clicomap.assistant.provider.request_json',timeout)
    looked=ask(state,'대안 사용량의 입력 원문을 보여줘.',config=object(),use_llm=True)
    assert looked['result']==state['result'] and looked['extraction']['read_only']
    assert looked['extraction']['failure_code']=='timeout' and looked['interpreter']=='local_fallback'
    assert '인용 가능한 사용자 원문은 계산 기록에 저장되어 있지 않습니다' in looked['messages'][-1]['content']
    altered=deepcopy(state)
    altered['result']['inputs'][0]['value']=999
    rejected=ask(altered,'대안 사용량의 입력 원문을 보여줘.')
    assert rejected['extraction']['read_only'] and '무결성을 확인할 수 없습니다' in rejected['messages'][-1]['content']

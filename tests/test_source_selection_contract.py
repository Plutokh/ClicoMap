"""Exercise input handoff invariants independently of individual policy wording."""

from itertools import permutations

import pytest

from clicomap.assistant import provider
from clicomap.assistant.source_selection import SelectionError, select


QUESTION = '예산 3억 원. 2027-11-01 시작. 일 운영비 27만 원.'
FIELDS = [
    dict(key='budget',value=300_000_000,quote='예산 3억 원'),
    dict(key='start',value='2027-11-01',quote='2027-11-01 시작'),
    dict(key='daily_cost',value=270_000,quote='일 운영비 27만 원'),
]
INSTRUCTION = '입력의 이름과 단위를 확인하세요.'


@pytest.mark.parametrize('ordering',list(permutations(range(len(FIELDS)))))
def test_confirmed_set_delivers_every_unchanged_candidate_in_application_order(monkeypatch,ordering):
    def accept(_prompt,payload,schema,**kwargs):
        allowed = payload['source_inputs']
        assert schema['properties']['input_ids']['items']['enum']==[row['id'] for row in allowed]
        return {'input_ids':[allowed[i]['id'] for i in ordering]}

    monkeypatch.setattr(provider,'request_json',accept)
    applied = select(QUESTION,FIELDS,INSTRUCTION,object())
    assert [{key:value for key,value in row.items() if key!='id'} for row in applied]==FIELDS


@pytest.mark.parametrize('invalid',[
    [], [dict(FIELDS[0],quote='3억원')], [dict(FIELDS[0],quote='')],
    [dict(FIELDS[0],value=float('nan'))], [FIELDS[0],dict(FIELDS[0],value=1)],
    [dict(FIELDS[0],id='external_id')], [{'key':'start','quote':FIELDS[1]['quote']}],
])
def test_wrong_or_unbound_candidates_stop_before_the_llm(monkeypatch,invalid):
    def unexpected(*args,**kwargs):
        pytest.fail('원문 근거를 확인하기 전에 AI를 호출했습니다.')

    monkeypatch.setattr(provider,'request_json',unexpected)
    with pytest.raises(SelectionError) as error:
        select(QUESTION,invalid,INSTRUCTION,object())
    assert error.value.code=='source_mismatch'


@pytest.mark.parametrize('invalid',[
    {'input_ids':['input_1','input_2']},
    {'input_ids':['input_1','input_2','input_2']},
    {'input_ids':['input_1','input_2','other_id']},
    {'input_ids':['input_1','input_2','input_3'],'value':840_000},
])
def test_an_incomplete_or_modified_confirmation_never_delivers_a_partial_set(monkeypatch,invalid):
    requests = []

    def verify(_prompt,payload,_schema,**kwargs):
        requests.append(payload)
        return invalid

    monkeypatch.setattr(provider,'request_json',verify)
    with pytest.raises(SelectionError) as error:
        select(QUESTION,FIELDS,INSTRUCTION,object())
    assert error.value.code=='schema_mismatch' and len(requests)==2
    assert requests[0]['source_inputs']==requests[1]['source_inputs']


def test_a_missing_id_may_be_recovered_without_changing_candidates(monkeypatch):
    calls = []

    def verify(_prompt,payload,_schema,**kwargs):
        calls.append(payload)
        ids = [row['id'] for row in payload['source_inputs']]
        return {'input_ids':ids[:-1] if len(calls)==1 else ids}

    monkeypatch.setattr(provider,'request_json',verify)
    assert len(select(QUESTION,FIELDS,INSTRUCTION,object()))==3
    assert calls[0]['source_inputs']==calls[1]['source_inputs']
    assert 'input_3' in calls[1]['validation_feedback']


def test_literal_value_in_an_explicit_example_is_not_grounded(monkeypatch):
    from clicomap.assistant.source_draft import evidenced_quotes

    example = '예산 3억 원은 예시일 뿐입니다. 실제 기준은 2027-11-01 시작입니다.'
    monkeypatch.setattr(provider,'request_json',lambda *args,**kwargs:pytest.fail('An illustrative value reached AI'))
    with pytest.raises(SelectionError) as caught:
        select(example,[FIELDS[0]],INSTRUCTION,object())
    assert caught.value.code=='source_mismatch'
    assert evidenced_quotes([FIELDS[0]['quote'],FIELDS[1]['quote']],[dict(role='user',content=example)])==[FIELDS[1]['quote']]


def test_operative_occurrence_can_ground_the_same_value_mentioned_in_an_example(monkeypatch):
    example = '예산 3억 원은 예시일 뿐입니다. 이번 계산은 예산 3억 원으로 진행해 주세요.'

    def accept(_instructions,payload,_schema,**_kwargs):
        assert payload['question']=='이번 계산은 예산 3억 원으로 진행해 주세요.'
        return {'input_ids':['input_1']}

    monkeypatch.setattr(provider,'request_json',accept)
    row, = select(example,[FIELDS[0]],INSTRUCTION,object())
    assert row['value']==300_000_000


def test_heading_scope_verifies_actual_inputs_without_old_table_values(monkeypatch):
    from clicomap.assistant.source_draft import evidenced_quotes

    wording = '예시:\n예산 3억 원\n2027-11-01 시작\n실제 입력:\n일 운영비 27만 원.'
    quotes = [row['quote'] for row in FIELDS]
    assert evidenced_quotes(quotes,[dict(role='user',content=wording)])==[quotes[-1]]

    def confirm(_instructions,payload,_schema,**_kwargs):
        assert payload['question']=='일 운영비 27만 원.'
        assert [row['key'] for row in payload['source_inputs']]==['daily_cost']
        return {'input_ids':['input_1']}

    monkeypatch.setattr(provider,'request_json',confirm)
    for row in FIELDS[:-1]:
        with pytest.raises(SelectionError,match='원문'):
            select(wording,[row],INSTRUCTION,object())
    assert select(wording,FIELDS[-1:],INSTRUCTION,object())[0]['quote']==quotes[-1]


@pytest.mark.parametrize('scope',['두 번째 안','첫 번째 안',''])
def test_confirmation_scope_must_be_present_in_the_operative_text(monkeypatch,scope):
    wording='예시: 두 번째 안. 실제 입력: 예산 3억 원으로 진행해 주세요.'
    row=dict(FIELDS[0],scope_quote=scope)
    monkeypatch.setattr(provider,'request_json',lambda *args,**kwargs:pytest.fail('원문에 없는 확인 범위가 전달됐습니다.'))
    with pytest.raises(SelectionError) as error:
        select(wording,[row],INSTRUCTION,object())
    assert error.value.code=='source_mismatch'

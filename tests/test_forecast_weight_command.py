"""Free wording must reach a typed model command, not a generic unchanged notice."""
from copy import deepcopy
from fractions import Fraction

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.assistant import provider
from clicomap.assistant.grounded_reply import applied_ai_inputs
from forecast_record_support import ask,project,weighted,PLAIN_OPENING,WEIGHT


CONFIG=provider.connection('https://api.groq.com/openai/v1','openai/gpt-oss-120b','test-key')


def change(field,quote,mode='absolute',basis=''):
    return dict(field=field,quote=quote,mode=mode,basis_quote=basis)


def command(text,changes=(),operation='apply',view='current',unsupported=()):
    return dict(operation=operation,view=view,view_quote=text if view=='switches' else '',changes=list(changes),request_quote=text,unsupported_changes=list(unsupported))


@pytest.fixture(scope='module')
def normal():
    return ask(ask(None,PLAIN_OPENING),WEIGHT)


def install(monkeypatch,reply):
    calls=[]
    def choose(instructions,payload,schema,**kwargs):
        calls.append((payload,schema))
        if 'lead' in schema['properties']:
            return dict(lead=payload['options'][0]['key'])
        return wire(reply,payload)
    monkeypatch.setattr(provider,'request_json',choose)
    return calls


def wire(reply,payload):
    choices=payload['source_changes']
    result={key:value for key,value in reply.items() if key!='changes'}
    result['change_ids']=[]
    for change in reply['changes']:
        found=next((row['id'] for row in choices if all(row[key]==value for key,value in change.items())), 'generated_unsafe')
        result['change_ids'].append(found)
    return result


@pytest.mark.parametrize('text,quoted,mode,basis,expected',[
    ('다른 조건은 그대로 두고, 고농도일을 놓치는 걸 평소 시행보다 0.4배 중요하게 보면 추천은?','0.4배','absolute','','0.4'),
    ('미대응 가중치를 0.4로 놓고 나머지는 유지해줘','0.4','absolute','','0.4'),
    ('평소 시행 대비 놓치는 날의 부담을 1/3배로 따져줘','1/3배','absolute','','1/3'),
    ('현재 비중의 절반으로 낮춰줘','절반','scale','현재 비중','1'),
    ('현재 가중치의 두 배로 평가해줘','두 배','scale','현재 가중치','4'),
    ('0.4배가 아니라 0.6배로 중요도를 다시 봐줘','0.6배','absolute','','0.6'),
    ('예산 2억원은 그대로 두고 미대응 가중치만 0.4로 놓아줘','0.4','absolute','','0.4'),
])
def test_free_weight_operations_are_grounded_and_preserve_all_other_conditions(normal,monkeypatch,text,quoted,mode,basis,expected):
    before=deepcopy(normal)
    calls=install(monkeypatch,command(text,[change('response_weight_ratio',quoted,mode,basis)]))
    state=ask(normal,text,use_llm=True,config=CONFIG)
    assert applied_ai_inputs(state)==1
    assert state['extraction']['applied_fields']==dict(response_weight_ratio=expected)
    run=project(state)
    assert run['method_id']=='forecast_weight' and run['request']['budget_krw']==200_000_000
    assert state['forecast_context']['replay_choice']['ratio']==expected
    assert any(f'× {expected} +' in row.expression for row in run['columns'][1])
    if mode=='scale':
        assert run['columns'][1][0].expression==f'2배 × {"0.5" if quoted=="절반" else "2"} = {expected}배'
        later=ask(state,'0.6배로 비교해줘')
        assert 'input_transformations' not in later['forecast_context']['replay_choice']
    assert state['result']==normal['result'] and normal==before
    assert len(calls)==1 and calls[0][0]['current']['current_weight']=='2'
    assert 'changes' not in calls[0][1]['properties']
    assert calls[0][1]['properties']['change_ids']['items']['enum']


@pytest.mark.parametrize('text',[
    '어느 정도로 중요하게 봐야 추천이 바뀌는지도 알려줘.',
    '가중치가 달라지면 유리한 쪽이 달라지는 경계를 보고 싶어',
    '지금 추천 대신 다른 대안이 유리해지는 비중은 어디쯤이야?',
])
def test_free_switch_request_is_an_actual_llm_selected_model_operation(normal,monkeypatch,text):
    install(monkeypatch,command(text,operation='inspect',view='switches'))
    state=ask(normal,text,use_llm=True,config=CONFIG)
    assert applied_ai_inputs(state)==1
    assert state['extraction']['applied_fields']==dict(forecast_analysis_action='순위 전환점 보기')
    run=project(state)
    assert run['method_id']=='forecast_switch' and run['columns'][2][0].expression=='0.5배'
    assert state['forecast_context']['replay_choice']['ratio']=='2'


def test_free_two_field_edit_compiles_both_actual_inputs_and_original_payment_dates(weighted,monkeypatch):
    text='전체금액은 6억2500만원이면 좋겠고, 미대응 가중치는 3으로 같이 봐줘'
    install(monkeypatch,command(text,[change('budget_krw','6억2500만원'),change('response_weight_ratio','3')]))
    state=ask(weighted,text,use_llm=True,config=CONFIG)
    assert applied_ai_inputs(state)==2
    assert state['extraction']['applied_fields']==dict(budget_krw=625_000_000,response_weight_ratio='3')
    run=project(state)
    assert run['request']['budget_krw']==625_000_000
    assert [(r['date'],r['amount_krw']) for r in run['request']['releases']]==[('2026-01-01',200_000_000),('2026-03-01',425_000_000)]
    assert state['result']==weighted['result']


@pytest.mark.parametrize('text,quoted',[
    ('가중치를 0.4배로 하고 환급은 2일 뒤로 바꿔줘','0.4배'),
    ('가중치를 0.4배로 하고 주말도 빼줘','0.4배'),
    ('가중치를 0.4배로 하고 평가기간은 3년으로 바꿔줘','0.4배'),
    ('비중을 0.4배로 봐줘','0.5배'),
    ('비중을 2e100배로 봐줘','2e100배'),
])
def test_unsupported_or_ungrounded_changes_never_partially_apply(normal,monkeypatch,text,quoted):
    install(monkeypatch,command(text,[change('response_weight_ratio',quoted)]))
    state=ask(normal,text,use_llm=True,config=CONFIG)
    scope=state['forecast_context']['replay_choice']
    assert scope['ratio']=='2' and scope.get('input_pending')
    assert applied_ai_inputs(state)==0 and state['extraction']['interpreter']=='llm_rejected'
    run = project(state)
    assert 'prompt' in run and not run.get('metrics')
    assert state['result']==normal['result']


def test_engine_budget_bounds_roll_back_both_fields_and_next_command_can_recover(weighted,monkeypatch):
    text='전체금액 9억원, 미대응 비중은 3배로 함께 검토해줘'
    install(monkeypatch,command(text,[change('budget_krw','9억원'),change('response_weight_ratio','3배')]))
    state=ask(weighted,text,use_llm=True,config=CONFIG)
    scope=state['forecast_context']['replay_choice']
    assert scope['ratio']=='2' and scope['notice_amount']==552_000_000
    assert applied_ai_inputs(state)==0 and 'prompt' in project(state)
    recovered=ask(state,'순위가 바뀌는 배수 보기')
    assert project(recovered)['method_id']=='forecast_switch'
    assert 'input_pending' not in recovered['forecast_context']['replay_choice']


def test_provider_failure_preserves_conditions_as_a_recheck_and_never_claims_local_success(normal,monkeypatch):
    def unavailable(*args,**kwargs):
        raise provider.ProviderError('http_rate_limit')
    monkeypatch.setattr(provider,'request_json',unavailable)
    state=ask(normal,'어느 정도로 중요하게 봐야 추천이 바뀌는지도 알려줘.',use_llm=True,config=CONFIG)
    assert state['extraction']['interpreter']=='llm_rejected'
    assert state['extraction']['failure_code']=='http_rate_limit' and applied_ai_inputs(state)==0
    assert project(state)['prompt'] and state['forecast_context']['replay_choice']['ratio']=='2'
    assert state['extraction']['provider_retry']['question']=='어느 정도로 중요하게 봐야 추천이 바뀌는지도 알려줘.'


def test_real_invalid_context_quote_is_rejected_and_feedback_repairs_the_actual_command(normal,monkeypatch):
    text='다른 조건은 그대로 두고, 고농도일을 놓치는 걸 평소 시행보다 0.4배 중요하게 보면 추천은?'
    first=command(text,[change('response_weight_ratio','0.4배','scale','"current_weight": "2"')],view='switches')
    second=command(text,[change('response_weight_ratio','0.4배')])
    seen=[]
    def choose(instructions,payload,schema,**kwargs):
        seen.append(payload)
        return first if len(seen)==1 else wire(second,payload)
    monkeypatch.setattr(provider,'request_json',choose)
    state=ask(normal,text,use_llm=True,config=CONFIG)
    assert applied_ai_inputs(state)==1 and state['extraction']['ai_attempts']==2
    assert state['forecast_context']['replay_choice']['ratio']=='0.4'
    assert project(state)['method_id']=='forecast_weight'
    assert seen[1]['validation_feedback'] and seen[1]['previous_proposal']==first


def test_source_catalog_excludes_the_real_wrong_modes_and_paraphrased_basis(normal,weighted):
    from clicomap.assistant.forecast_command_catalog import build
    from clicomap.assistant.forecast_weight_command import source_schema
    doc=normal['result']['document'];scope=normal['forecast_context']['replay_choice']
    text='다른 조건은 그대로 두고, 고농도일을 놓치는 걸 평소 시행보다 0.4배 중요하게 보면 추천은?'
    choices,_=build(text,scope,doc)
    assert [(row['field'],row['mode'],row['resulting_value']) for row in choices]==[('response_weight_ratio','absolute','0.4')]
    choices,_=build('현재 가중치의 두 배로 다시 평가해줘',scope,doc)
    assert [(row['mode'],row['resulting_value']) for row in choices]==[('scale','4')]
    state=ask(weighted,'예산을 6억2500만원으로')
    scope=state['forecast_context']['replay_choice'];doc=state['result']['document']
    schema,choices=source_schema('지금 예산의 1.04배로 조정하고 비중은 유지해줘',scope,doc)
    assert [(row['field'],row['mode'],row['basis_quote'],row['resulting_value']) for row in choices]==[
        ('budget_krw','scale','지금 예산','650000000')]
    assert schema['properties']['change_ids']['items']['enum']==[choices[0]['id']]


def test_pending_first_record_hides_old_numeric_result_and_preserves_raw_question(normal,monkeypatch):
    text='가중치를 0.4배로 하고 주말도 빼줘'
    install(monkeypatch,command(text,[change('response_weight_ratio','0.4배')]))
    state=ask(normal,text,use_llm=True,config=CONFIG)
    app=AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.model_implementation import render\nrender(st.session_state.saved)',default_timeout=90)
    app.session_state['saved']=state
    app.run()
    assert not app.exception
    summary=next(row.proto.body for row in app.get('html') if 'cw-calculation-record' in row.proto.body)
    assert project(state)['prompt'] in summary
    assert '21점' not in summary and '8점' not in summary
    assert state['messages'][-2]['content']==text

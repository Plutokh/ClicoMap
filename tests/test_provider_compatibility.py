"""Provider failures are staged, bounded and safe; no actual network is used."""
import json
from urllib.error import HTTPError,URLError

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation_parse import llm_patch


SECRET='sk-synthetic-provider-key-not-live'
BASE='https://synthetic-provider.invalid/v1'
MODEL='synthetic-provider-model'
SCHEMA=dict(type='object',properties=dict(route={'type':['string','null']},updates=dict(type='array',items=dict(
    type='object',properties=dict(key={'type':'string'},value={'type':['number','string','null']},quote={'type':'string'}),
    required=['key','value','quote'],additionalProperties=False))),required=['route','updates'],additionalProperties=False)
VALID=dict(route='portfolio',updates=[dict(key='nox_minimum_tonnes',value=.1,quote='NOx 최소100kg')])


class Response:
    def __init__(self,data,*,raw=False):self.raw=data if raw else json.dumps(data,ensure_ascii=False).encode('utf-8')
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def read(self,size):return self.raw[:size]


def config(protocol='chat_completions'):
    return provider.connection(BASE,MODEL,SECRET,protocol)


def chat(content,finish='stop',**message):
    return dict(choices=[dict(finish_reason=finish,message=dict(content=content,**message))])


def transport(monkeypatch,data,*,raw=False):
    calls=[]
    def send(request,timeout):
        calls.append(request)
        assert timeout==25 and request.get_header('Authorization')=='Bearer '+SECRET
        return Response(data,raw=raw)
    monkeypatch.setattr(provider,'urlopen',send)
    return calls


def assert_safe(error,code):
    assert isinstance(error,ValueError) and isinstance(error,provider.ProviderError)
    assert error.code==code and code in {e.value for e in provider.ProviderErrorCode}
    assert not any(v in str(error)+repr(error)+json.dumps(error.__dict__) for v in (SECRET,BASE,MODEL,'SENSITIVE_RAW_RESPONSE'))


@pytest.mark.parametrize('wrapped',[
    lambda s:s,
    lambda s:'```json\n'+s+'\n```',
    lambda s:'  ```JSON\n'+s+'\n```  ',
    lambda s:'<think>Do not expose this reasoning or extract its example {"bad":1}.</think>\n'+s,
    lambda s:'<think>reasoning</think>\n```json\n'+s+'\n```',
])
def test_complete_bounded_wrappers_are_accepted_without_model_specific_flags(monkeypatch,wrapped):
    calls=transport(monkeypatch,chat(wrapped(json.dumps(VALID))))
    assert provider.request_json('조건만 추출',{'question':'NOx 최소100kg'},SCHEMA,config=config())==VALID
    assert len(calls)==1
    body=json.loads(calls[0].data)
    assert body['stream'] is False and body['max_tokens']==1800
    assert body['response_format']['json_schema']['schema']==SCHEMA
    assert 'chat_template_kwargs' not in body
    assert SECRET not in calls[0].data.decode()


@pytest.mark.parametrize('data,code',[
    (chat('{','length'),'output_incomplete'),
    (chat(None),'output_empty'),(chat('  '),'output_empty'),
    (chat('SENSITIVE_RAW_RESPONSE',refusal='SENSITIVE_RAW_RESPONSE'),'output_refused'),
    (chat(None,'content_filter'),'output_refused'),
    (chat('{}','tool_calls'),'output_unsupported'),
    (chat('{}',tool_calls=[{'arguments':'SENSITIVE_RAW_RESPONSE'}]),'output_unsupported'),
    (chat('{}',function_call={'arguments':'SENSITIVE_RAW_RESPONSE'}),'output_unsupported'),
    (chat('{}',finish='unknown-sensitive'),'response_shape'),
    (chat([]),'response_shape'),({'choices':[]},'response_shape'),
    ({'choices':[None]},'response_shape'),({'choices':[{'finish_reason':'stop','message':None}]},'response_shape'),
    ({'error':{'message':'SENSITIVE_RAW_RESPONSE'}},'response_shape'),
])
def test_chat_termination_content_and_envelope_failures_have_safe_codes(monkeypatch,data,code):
    transport(monkeypatch,data)
    with pytest.raises(provider.ProviderError) as caught:
        provider.request_json('抽出',{},SCHEMA,config=config())
    assert_safe(caught.value,code)


@pytest.mark.parametrize('text,code',[
    ('SENSITIVE_RAW_RESPONSE '+json.dumps(VALID),'output_format'),
    (json.dumps(VALID)+' trailing prose','output_format'),
    (json.dumps(VALID)+json.dumps(VALID),'output_format'),
    ('{"route":"portfolio","updates":[],"route":null}','output_format'),
    ('{"route":"portfolio","updates":[{"key":"x","key":"y","value":1,"quote":"x"}]}','output_format'),
    ('{"route":"portfolio","updates":[NaN]}','output_format'),
    ('{"route":"portfolio","updates":[Infinity]}','output_format'),
    ('{"route":"portfolio","updates":[1e999]}','output_format'),
    ('<think>SENSITIVE_RAW_RESPONSE '+json.dumps(VALID),'output_incomplete'),
    ('<think>SENSITIVE_RAW_RESPONSE</think>','output_empty'),
    ('```json\n'+json.dumps(VALID),'output_format'),
])
def test_malformed_or_ambiguous_output_is_not_repaired_or_scanned(monkeypatch,text,code):
    transport(monkeypatch,chat(text))
    with pytest.raises(provider.ProviderError) as caught:provider.request_json('조건',{},SCHEMA,config=config())
    assert_safe(caught.value,code)


@pytest.mark.parametrize('value',[
    [],{},dict(route='portfolio'),dict(route='portfolio',updates=[],extra='SENSITIVE_RAW_RESPONSE'),
    dict(route='portfolio',updates='SENSITIVE_RAW_RESPONSE'),
    dict(route='portfolio',updates=[dict(key='days',value=3,quote=False)]),
    dict(route='portfolio',updates=[dict(key='days',value=3,quote='3일',extra=0)]),
    dict(route='portfolio',updates=[dict(key='days',value=True,quote='3일')]),
])
def test_successful_json_with_unexpected_nested_schema_is_separate_failure(monkeypatch,value):
    transport(monkeypatch,chat(json.dumps(value)))
    with pytest.raises(provider.ProviderError) as caught:provider.request_json('조건',{},SCHEMA,config=config())
    assert_safe(caught.value,'schema_mismatch')


@pytest.mark.parametrize('status,code',[(401,'http_authentication'),(403,'http_forbidden'),(429,'http_rate_limit'),
    (400,'http_error'),(408,'timeout'),(500,'http_unavailable'),(502,'http_unavailable'),(503,'http_unavailable'),
    (504,'http_unavailable'),(301,'redirect_blocked'),(307,'redirect_blocked')])
def test_http_failures_are_not_reported_as_json_or_connection_settings(monkeypatch,status,code):
    def send(*a,**k):raise HTTPError(BASE,status,SECRET+' SENSITIVE_RAW_RESPONSE',None,None)
    monkeypatch.setattr(provider,'urlopen',send)
    with pytest.raises(provider.ProviderError) as caught:provider.probe(config())
    assert_safe(caught.value,code)


@pytest.mark.parametrize('exception,code',[
    (URLError('SENSITIVE_RAW_RESPONSE '+SECRET),'connection'),(TimeoutError(SECRET),'timeout'),
    (URLError(TimeoutError(SECRET)),'timeout'),(OSError(SECRET),'connection')])
def test_transport_failures_never_copy_raw_error_messages(monkeypatch,exception,code):
    def send(*a,**k):raise exception
    monkeypatch.setattr(provider,'urlopen',send)
    with pytest.raises(provider.ProviderError) as caught:provider.probe(config())
    assert_safe(caught.value,code)


@pytest.mark.parametrize('raw,code',[(b'SENSITIVE_RAW_RESPONSE not JSON','response_json'),(b'\xff\xfe','response_json'),
    (b'x'*256001,'response_too_large')],ids=['invalid-json','invalid-utf8','oversize'])
def test_raw_response_limits_and_outer_json_are_distinct(monkeypatch,raw,code):
    transport(monkeypatch,raw,raw=True)
    with pytest.raises(provider.ProviderError) as caught:provider.probe(config())
    assert_safe(caught.value,code)


@pytest.mark.parametrize('data,code',[
    ({'status':'incomplete','incomplete_details':{'reason':'max_output_tokens'}},'output_incomplete'),
    ({'status':'failed','error':{'message':'SENSITIVE_RAW_RESPONSE'}},'output_incomplete'),
    ({'status':'completed','output':[{'content':[{'type':'refusal','refusal':'SENSITIVE_RAW_RESPONSE'}]}]},'output_refused'),
    ({'status':'completed','output':[]},'output_empty'),
    ({'status':'completed','output':[{'content':None}]},'response_shape'),
])
def test_responses_failures_keep_same_safe_diagnostic_contract(monkeypatch,data,code):
    transport(monkeypatch,data)
    with pytest.raises(provider.ProviderError) as caught:provider.probe(config('responses'))
    assert_safe(caught.value,code)


def test_responses_completed_output_and_request_contract_is_preserved(monkeypatch):
    calls=transport(monkeypatch,dict(status='completed',output=[dict(type='reasoning'),dict(content=[dict(type='output_text',text='{"ok":true}')])]))
    assert provider.probe(config('responses')) is True
    body=json.loads(calls[0].data)
    assert calls[0].full_url.endswith('/responses') and body['store'] is False
    assert body['max_output_tokens']==1800 and body['text']['format']['strict'] is True


def test_probe_success_does_not_claim_complex_extraction_success(monkeypatch):
    responses=iter([chat('{"ok":true}'),chat('{"route":"portfolio",','length')]);calls=[]
    def send(request,timeout):calls.append(request);return Response(next(responses))
    monkeypatch.setattr(provider,'urlopen',send)
    assert provider.probe(config()) is True
    with pytest.raises(provider.ProviderError) as caught:
        llm_patch('NOx 최소100kg을 가장 적은 공공지원금으로 달성해줘',{},[],config())
    assert_safe(caught.value,'output_incomplete')
    assert len(calls)==2


def test_probe_false_and_configuration_errors_are_safe(monkeypatch):
    transport(monkeypatch,chat('{"ok":false}'))
    with pytest.raises(provider.ProviderError) as caught:provider.probe(config())
    assert_safe(caught.value,'probe_unconfirmed')
    with pytest.raises(provider.ProviderError) as caught:provider.probe(object())
    assert_safe(caught.value,'configuration')


def test_intake_uses_bounded_longer_wait_and_only_usable_region_context(monkeypatch):
    calls=[]
    def send(request,timeout):
        calls.append((json.loads(request.data),timeout))
        return Response(chat('{"route":"portfolio","updates":[]}'))
    monkeypatch.setattr(provider,'urlopen',send)
    regions=[dict(code='11680',name='서울특별시 강남구'),dict(code='31140',name='울산광역시 남구')]
    llm_patch('NOx 최소100kg을 가장 적은 공공지원금으로 달성해줘',{},regions,config())
    llm_patch('서울 강남구에서 같은 목표로',{},regions,config())
    assert all(timeout==60 for _,timeout in calls)
    payloads=[json.loads(body['messages'][1]['content']) for body,_ in calls]
    assert payloads[0]['regions']==[] and payloads[1]['regions']==[regions[0]]
    assert payloads[0]['question']=='NOx 최소100kg을 가장 적은 공공지원금으로 달성해줘'
    assert payloads[0]['intent_hint']=='portfolio' and 'area_m2' not in calls[0][0]['messages'][0]['content']
    assert '지역·기간·예산이 빠졌다는 이유로' in calls[0][0]['messages'][0]['content']
    schema=calls[0][0]['response_format']['json_schema']['schema']
    assert 'nox_minimum_tonnes' in schema['properties']['updates']['items']['properties']['key']['enum']
    assert 'pollutant' not in schema['properties']['updates']['items']['properties']['key']['enum']


@pytest.mark.parametrize('timeout',[0,61,float('inf'),True,'60'])
def test_unbounded_or_invalid_wait_is_not_sent(monkeypatch,timeout):
    monkeypatch.setattr(provider,'urlopen',lambda *a,**k:pytest.fail('No request should be sent'))
    with pytest.raises(provider.ProviderError) as caught:provider.request_json('조건',{},SCHEMA,config=config(),timeout_seconds=timeout)
    assert_safe(caught.value,'configuration')


def test_qwen3_intake_disables_optional_reasoning_without_changing_question(monkeypatch):
    calls=[]
    def send(request,timeout):
        calls.append(json.loads(request.data));return Response(chat('{"ok":true}'))
    monkeypatch.setattr(provider,'urlopen',send)
    qwen=provider.connection(BASE,'Qwen3.8-Flash-Next-NVFP4',SECRET)
    assert provider.probe(qwen)
    body=calls[0]
    assert body['chat_template_kwargs']=={'enable_thinking':False} and body['max_tokens']==4096
    assert body['messages'][0]['content'].endswith('/no_think')
    assert json.loads(body['messages'][1]['content'])=={'check':'connection'}
    calls.clear();assert provider.probe(config())
    assert 'chat_template_kwargs' not in calls[0] and '/no_think' not in calls[0]['messages'][0]['content']


@pytest.mark.parametrize('status',[400,422])
def test_qwen_optional_template_rejection_retries_once_with_standard_body(monkeypatch,status):
    calls=[]
    def send(request,timeout):
        body=json.loads(request.data);calls.append(body)
        if len(calls)==1:raise HTTPError(BASE,status,'private response '+SECRET,None,None)
        return Response(chat('{"ok":true}'))
    monkeypatch.setattr(provider,'urlopen',send)
    assert provider.probe(provider.connection(BASE,'Qwen3.8-Flash-Next-NVFP4',SECRET))
    assert len(calls)==2 and 'chat_template_kwargs' in calls[0] and 'chat_template_kwargs' not in calls[1]
    assert 'response_format' in calls[0] and 'response_format' not in calls[1]
    assert calls[0]['messages']==calls[1]['messages']


def test_qwen_optional_template_never_retries_authentication(monkeypatch):
    calls=[]
    def send(*args,**kwargs):
        calls.append(True);raise HTTPError(BASE,401,SECRET,None,None)
    monkeypatch.setattr(provider,'urlopen',send)
    with pytest.raises(provider.ProviderError) as caught:provider.probe(provider.connection(BASE,'Qwen3.8-Flash-Next-NVFP4',SECRET))
    assert_safe(caught.value,'http_authentication');assert calls==[True]


def test_standard_chat_can_fallback_once_if_schema_output_is_unsupported(monkeypatch):
    calls=[]
    def send(request,timeout):
        body=json.loads(request.data);calls.append(body)
        if 'response_format' in body:raise HTTPError(BASE,400,SECRET,None,None)
        return Response(chat('{"ok":true}'))
    monkeypatch.setattr(provider,'urlopen',send)
    assert provider.probe(config()) and len(calls)==2
    assert calls[0]['messages']==calls[1]['messages']

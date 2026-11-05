import json
from urllib.error import HTTPError
import pytest
from clicomap.assistant import provider
from clicomap.assistant.language import ALLOWED


class Response:
    def __init__(self,data):self.raw=json.dumps(data).encode()
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def read(self,size):return self.raw[:size]


def config():return provider.connection(provider.CAMPUS_BASE_URL,provider.CAMPUS_MODEL,'test-only-secret')


def chat(content,finish='stop',**message):
    return {'choices':[{'finish_reason':finish,'message':dict(content=content,**message)}]}


def test_campus_endpoint_payload_idna_and_key_isolation(monkeypatch):
    fields=dict.fromkeys(ALLOWED);fields.update(region='11680',days=2)
    result=dict(fields=fields,policy_kind='vehicle_restriction')
    def send(request,timeout):
        body=json.loads(request.data)
        assert request.full_url=='http://'+ 'chat.융인.서버.한국'.encode('idna').decode()+'/api/chat/completions'
        assert body['model']==provider.CAMPUS_MODEL and body['stream'] is False and timeout==25
        assert body['response_format']['json_schema']['strict'] is True and 'test-only-secret' not in json.dumps(body)
        assert request.get_header('Authorization')=='Bearer test-only-secret'
        return Response(chat('```json\n'+json.dumps(result)+'\n```'))
    monkeypatch.setattr(provider,'urlopen',send)
    assert provider.extract('강남구 차량규제 이틀',[dict(code='11680',name='서울 강남구')],config=config())==result
    assert 'test-only-secret' not in repr(config())


@pytest.mark.parametrize('data',[chat('{}','length'),chat('{}',refusal='no'),chat('{}',tool_calls=[{}]),
    chat('no JSON'),chat('{"ok":NaN}'),chat('{"ok":true,"ok":false}'),{'choices':[]},chat(None)])
def test_invalid_chat_sanitized(monkeypatch,data):
    monkeypatch.setattr(provider,'urlopen',lambda *a,**k:Response(data))
    with pytest.raises(ValueError) as error:provider.probe(config())
    assert 'test-only-secret' not in str(error.value)


def test_http_failure_and_redirect_do_not_expose_key(monkeypatch):
    def send(*a,**k):raise HTTPError('https://x.test',401,'test-only-secret',None,None)
    monkeypatch.setattr(provider,'urlopen',send)
    with pytest.raises(ValueError,match='연결 주소') as error:provider.probe(config())
    assert 'test-only-secret' not in str(error.value)
    assert provider._NoRedirect().redirect_request(None,None,302,'',{},'https://other.test') is None


@pytest.mark.parametrize('url',['file:///secret','http://u:p@host/api','https://host/api?key=x','https://host/api#x','http://bad host/api','http://host:bad/api'])
def test_invalid_settings(url):
    with pytest.raises(ValueError):provider.connection(url,'model','key')


def test_environment_protocol_and_no_secret_repr(monkeypatch):
    monkeypatch.setenv('CLICOMAP_ASSISTANT_BASE_URL',provider.CAMPUS_BASE_URL)
    monkeypatch.setenv('CLICOMAP_ASSISTANT_MODEL',provider.CAMPUS_MODEL)
    monkeypatch.setenv('OPENAI_API_KEY','test-only-secret')
    monkeypatch.delenv('CLICOMAP_ASSISTANT_PROTOCOL',raising=False)
    assert provider.configured() and provider.environment_connection().protocol=='chat_completions'


def test_probe_bool_is_strict(monkeypatch):
    monkeypatch.setattr(provider,'urlopen',lambda *a,**k:Response(chat('{"ok":1}')))
    with pytest.raises(ValueError):provider.probe(config())

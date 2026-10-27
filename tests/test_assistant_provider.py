import json
import pytest
from assistant_support import regions
from clicomap.assistant import provider
from clicomap.assistant.language import interpret, ALLOWED


class Response:
    def __init__(self, data): self.data = data
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def read(self, size): return json.dumps(self.data).encode()


def test_real_request_shape_with_mock_transport(monkeypatch):
    monkeypatch.setenv('OPENAI_API_KEY', 'test-only-do-not-log')
    monkeypatch.setenv('CLICOMAP_ASSISTANT_MODEL', 'test-model')
    def fake(request, timeout):
        body = json.loads(request.data)
        assert request.full_url == 'https://api.openai.com/v1/responses'
        assert body['store'] is False
        assert body['text']['format']['strict'] is True
        fields = dict.fromkeys(ALLOWED)
        fields.update(region='11680', days=2)
        return Response({'status': 'completed', 'output': [{'content': [{'type': 'output_text',
            'text': json.dumps(dict(fields=fields, policy_kind='vehicle_restriction'))}]}]})
    monkeypatch.setattr(provider, 'urlopen', fake)
    result = interpret('서울 강남구 차량규제 이틀', regions(), use_llm=True)
    assert result['interpreter'] == 'openai'
    assert result['fields']['days'] == 2


@pytest.mark.parametrize('response', [dict(status='incomplete'),
    dict(status='completed', output=[dict(content=[dict(type='refusal', refusal='no')])]),
    dict(status='completed', output=[dict(content=[dict(type='output_text', text='{}')])])])
def test_failures_fallback_without_secret(monkeypatch, response):
    monkeypatch.setenv('OPENAI_API_KEY', 'test-secret')
    monkeypatch.setenv('CLICOMAP_ASSISTANT_MODEL', 'test-model')
    monkeypatch.setattr(provider, 'urlopen', lambda *args, **kwargs: Response(response))
    result = interpret('서울 강남구 차량규제 이틀', regions(), use_llm=True)
    assert result['interpreter'] == 'local'
    assert result['warnings']
    assert 'test-secret' not in json.dumps(result)

import json

import pytest

from clicomap.assistant import provider


def test_groq_environment_never_uses_another_providers_key(monkeypatch):
    for key in ('GROQ_API_KEY','XAI_API_KEY','OPENAI_API_KEY','CLICOMAP_ASSISTANT_BASE_URL','CLICOMAP_ASSISTANT_MODEL','CLICOMAP_ASSISTANT_PROTOCOL'):
        monkeypatch.delenv(key,raising=False)
    monkeypatch.setenv('GROQ_API_KEY','synthetic-groq')
    c=provider.environment_connection()
    assert c.base_url==provider.GROQ_BASE_URL and c.model==provider.GROQ_MODEL and c.api_key=='synthetic-groq'
    monkeypatch.delenv('GROQ_API_KEY');monkeypatch.setenv('XAI_API_KEY','synthetic-other');monkeypatch.setenv('CLICOMAP_ASSISTANT_BASE_URL',provider.GROQ_BASE_URL)
    with pytest.raises(ValueError):provider.environment_connection()


def test_groq_oss_request_is_bounded_structured_and_identifies_app(monkeypatch):
    class Response:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def read(self,size):return b'{"choices":[{"finish_reason":"stop","message":{"content":"{\\"ok\\":true}"}}]}'
    def send(req,timeout):
        body=json.loads(req.data)
        assert req.full_url=='https://api.groq.com/openai/v1/chat/completions'
        assert req.get_header('User-agent')=='ClicoMap/1.0'
        assert body['reasoning_effort']=='low' and body['include_reasoning'] is False
        assert body['max_completion_tokens']==4096 and 'max_tokens' not in body
        assert body['response_format']['json_schema']['strict']
        assert 'chat_template_kwargs' not in body and 'synthetic-groq-secret' not in req.data.decode()
        return Response()
    monkeypatch.setattr(provider,'urlopen',send)
    assert provider.probe(provider.connection(provider.GROQ_BASE_URL,provider.GROQ_MODEL,'synthetic-groq-secret'))


def test_openai_platform_key_uses_responses_without_changing_existing_groq_connection(monkeypatch):
    class Response:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def read(self,size):return b'{"status":"completed","output":[{"type":"message","content":[{"type":"output_text","text":"{\\"ok\\":true}"}]}]}'

    def send(req,timeout):
        body=json.loads(req.data)
        assert req.full_url=='https://api.openai.com/v1/responses'
        assert req.get_header('Authorization')=='Bearer synthetic-openai'
        assert body['store'] is False and body['text']['format']['strict']
        assert 'synthetic-openai' not in req.data.decode()
        return Response()

    monkeypatch.setattr(provider,'urlopen',send)
    groq=provider.connection(provider.GROQ_BASE_URL,provider.GROQ_MODEL,'synthetic-groq')
    assert provider.probe(provider.connection(provider.OPENAI_BASE_URL,provider.OPENAI_MODEL,'synthetic-openai'))
    assert groq.protocol=='chat_completions'

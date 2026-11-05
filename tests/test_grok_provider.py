import json
from pathlib import Path

import pytest

from clicomap.assistant import provider


def clear(monkeypatch):
    for key in ['GROQ_API_KEY','XAI_API_KEY','OPENAI_API_KEY','CLICOMAP_ASSISTANT_BASE_URL','CLICOMAP_ASSISTANT_MODEL','CLICOMAP_ASSISTANT_PROTOCOL']:
        monkeypatch.delenv(key,raising=False)


def test_xai_environment_uses_grok_and_never_substitutes_openai_key(monkeypatch):
    clear(monkeypatch);monkeypatch.setenv('XAI_API_KEY','synthetic-xai')
    c=provider.environment_connection();assert c.base_url==provider.GROK_BASE_URL and c.model==provider.GROK_MODEL and c.api_key=='synthetic-xai'
    monkeypatch.delenv('XAI_API_KEY');monkeypatch.setenv('OPENAI_API_KEY','synthetic-other');monkeypatch.setenv('CLICOMAP_ASSISTANT_BASE_URL',provider.GROK_BASE_URL)
    with pytest.raises(ValueError):provider.environment_connection()


def test_blank_preferred_profile_blocks_old_connection_and_clear_keeps_it_disconnected(tmp_path,monkeypatch):
    clear(monkeypatch);monkeypatch.setattr(provider,'LOCAL_CONFIG_PATH',tmp_path/'assistant.local.json')
    provider.save_local_connection(provider.connection('https://old.example/v1','old','synthetic-old'))
    original=provider.LOCAL_CONFIG_PATH.read_bytes()
    preferred=tmp_path/'llm.local.json';preferred.write_text(json.dumps(dict(base_url=provider.GROK_BASE_URL,model=provider.GROK_MODEL,api_key='',protocol='chat_completions')))
    assert provider.default_connection() is None
    provider.save_local_connection(provider.connection(provider.GROK_BASE_URL,provider.GROK_MODEL,'synthetic-new'))
    assert provider.default_connection().api_key=='synthetic-new'
    provider.delete_local_connection();assert provider.default_connection() is None and provider.LOCAL_CONFIG_PATH.read_bytes()==original


def test_grok_payload_uses_schema_and_no_reasoning_without_a_live_call(monkeypatch):
    class Response:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def read(self,size):return b'{"choices":[{"finish_reason":"stop","message":{"content":"{\\"ok\\":true}"}}]}'
    def send(request,timeout):
        body=json.loads(request.data)
        assert request.full_url=='https://api.x.ai/v1/chat/completions'
        assert body['model']=='grok-4.3' and body['reasoning_effort']=='none'
        assert body['response_format']['json_schema']['strict'] and 'chat_template_kwargs' not in body
        assert 'synthetic-grok-secret' not in request.data.decode()
        return Response()
    monkeypatch.setattr(provider,'urlopen',send)
    assert provider.probe(provider.connection(provider.GROK_BASE_URL,provider.GROK_MODEL,'synthetic-grok-secret'))

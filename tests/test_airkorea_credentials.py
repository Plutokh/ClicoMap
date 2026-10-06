"""Prefer the documented local key over stale script-directory Streamlit secrets."""
from types import SimpleNamespace

from clicomap.utils import airkorea_api as api


def test_project_key_wins_over_nested_secrets_and_refreshes_without_restart(tmp_path, monkeypatch):
    path = tmp_path / 'secrets.toml'
    monkeypatch.setattr(api, 'LOCAL_SECRETS', path)
    monkeypatch.setattr(api, 'st', SimpleNamespace(session_state={}, secrets={'AIRKOREA_API_KEY': 'old-nested-key'}))
    monkeypatch.setenv('AIRKOREA_API_KEY', 'env-key')
    path.write_text('AIRKOREA_API_KEY = "new%2Bkey%3D"', encoding='utf-8-sig')
    assert api.get_api_key() == 'new+key='
    path.write_text('AIRKOREA_API_KEY = "updated-key"', encoding='utf-8')
    assert api.get_api_key() == 'updated-key'
    api.st.session_state['airkorea_api_key'] = 'session-key'
    assert api.get_api_key() == 'session-key'
    api.st.session_state.clear()
    assert api.get_api_key() == 'updated-key'


def test_missing_or_invalid_local_key_keeps_deployment_fallbacks(tmp_path, monkeypatch):
    path = tmp_path / 'secrets.toml'
    monkeypatch.setattr(api, 'LOCAL_SECRETS', path)
    monkeypatch.setattr(api, 'st', SimpleNamespace(session_state={}, secrets={'AIRKOREA_API_KEY': 'cloud-key'}))
    monkeypatch.setenv('AIRKOREA_API_KEY', 'env-key')
    for content in (None, 'invalid toml', 'AIRKOREA_API_KEY = 123', 'AIRKOREA_API_KEY = ""'):
        if content is not None:
            path.write_text(content, encoding='utf-8')
        assert api.get_api_key() == 'cloud-key'
    api.st.secrets.clear()
    assert api.get_api_key() == 'env-key'

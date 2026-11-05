"""Shared planning fixtures; test modules do not import each other."""
from planning_support import app, curve
from pathlib import Path
import pytest


@pytest.fixture(autouse=True)
def isolate_assistant_credentials(monkeypatch):
    """Tests must not read or transmit the developer's real local AI credentials."""
    from clicomap.assistant import provider
    monkeypatch.setattr(provider,'LOCAL_CONFIG_PATH',Path(__file__).parent/'__test_only_no_assistant_config__.json')
    for name in ('OPENAI_API_KEY','CLICOMAP_ASSISTANT_BASE_URL','CLICOMAP_ASSISTANT_MODEL','CLICOMAP_ASSISTANT_PROTOCOL'):
        monkeypatch.delenv(name,raising=False)

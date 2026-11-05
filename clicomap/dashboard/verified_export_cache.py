"""Content-keyed UI exports; a cache hit never trusts a result's seal alone."""
from hashlib import sha256
from pathlib import Path

import streamlit as st

from clicomap.planning.documents import fingerprint,dumps

MAX_CACHE_BODY_BYTES=2*1024**2


def _render(result,kind):
    if kind=='pathway':
        from clicomap.reporting.policy_pathways import exports
    elif kind=='forecast_review':
        from clicomap.assistant.conversation import exports
    else:raise ValueError('검증 캐시를 지원하지 않는 결과입니다.')
    return exports(result)


@st.cache_data(max_entries=8,show_spinner=False)
def _cached(_result,kind,engine_revision,content_digest):
    # _result is excluded from Streamlit's second, expensive recursive hash.
    # checked() hashes the complete current body before EVERY lookup. On a miss
    # the existing exporter performs full source/numerical replay validation.
    return _render(_result,kind)


def checked(result,kind,engine_revision,content_digest):
    body=dumps(result).encode('utf-8')
    if result.get('kind')!=kind or sha256(body).hexdigest()!=content_digest:
        raise ValueError('결과 내용과 검증 캐시의 지문이 다릅니다.')
    if len(body)>MAX_CACHE_BODY_BYTES:return _render(result,kind)
    return _cached(result,kind,engine_revision,content_digest)


def _forecast_revision(result=None):
    if result and result.get('document',{}).get('version')=='question_forecast_review_v4':
        from clicomap.data_access.regional_forecast import source_revision
        root=Path(__file__).resolve().parents[1]
        code=['dashboard/verified_export_cache.py','data_access/regional_forecast.py','planning/documents.py',
              'planning/forecast_input_clock.py','planning/regional_forecast_focus.py','planning/forecast_decision.py',
              'planning/forecast_review_focus.py','reporting/regional_forecast.py','reporting/forecast_review.py',
              'reporting/forecast_review_summary.py','reporting/conversation.py','assistant/conversation.py',
              'assistant/conversation_models.py']
        return ('regional_forecast_v4',tuple((name,sha256((root/name).read_bytes()).hexdigest()) for name in code),source_revision())
    if result and result.get('document',{}).get('version')=='question_forecast_review_v3':
        from clicomap.data_access.forecast_input_clock import source_revision as clock_revision
        from clicomap.data_access.paths import DataPaths
        root=Path(__file__).resolve().parents[1]
        code=['dashboard/verified_export_cache.py','data_access/forecast_input_clock.py','planning/documents.py',
            'planning/forecast_input_clock.py','planning/forecast_input_clock_focus.py','planning/forecast_review_focus.py',
            'reporting/forecast_input_clock.py','reporting/forecast_review_summary.py','reporting/forecast_review.py',
            'reporting/conversation.py','assistant/conversation.py','assistant/conversation_models.py']
        boundary=DataPaths.from_environment().boundary
        return ('input_clock_v3',tuple((name,sha256((root/name).read_bytes()).hexdigest()) for name in code),clock_revision(),
            (str(boundary),sha256(boundary.read_bytes()).hexdigest()))
    from clicomap.data_access.forecast_review import source_revision
    from clicomap.data_access.paths import DataPaths
    root=Path(__file__).resolve().parents[1]
    code=['dashboard/verified_export_cache.py','data_access/forecast_review.py','data_access/paths.py',
          'planning/documents.py','planning/forecast_review_focus.py','reporting/forecast_review.py',
          'reporting/forecast_review_summary.py','reporting/conversation.py','assistant/conversation.py',
          'assistant/conversation_models.py']
    boundary=DataPaths.from_environment().boundary
    return (tuple((name,sha256((root/name).read_bytes()).hexdigest()) for name in code),source_revision(),
            (str(boundary),sha256(boundary.read_bytes()).hexdigest()))


def forecast_bundle(result):
    return checked(result,'forecast_review',_forecast_revision(result),fingerprint(result))

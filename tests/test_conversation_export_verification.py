from copy import deepcopy
import json
from unittest.mock import Mock

import pytest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.pathway_conversation import calculate
from clicomap.planning import policy_pathways_v5
from clicomap.planning.documents import fingerprint
from clicomap.reporting import regional_forecast
from pathway_support import policy, request
from portfolio_support import resources


def test_pathway_export_runs_the_same_full_validation_once(monkeypatch):
    inputs = request(policies=[policy(id='bus', name='버스', existing=[dict(quantity=2, age_months=0, activity_used=0.)])])
    inputs = policy_pathways_v5.wrap(inputs, [dict(policy='bus', from_month=0, lag_months=6, ramp_months=0., basis='합성 시험')])
    result = calculate(dict(messages=[], fields={}, revision=0, result=None, history=[], question='합성 검증'), inputs)['result']
    assess = Mock(wraps=policy_pathways_v5.assess)
    monkeypatch.setattr(policy_pathways_v5, 'assess', assess)
    assert json.loads(exports(result)['json']) == result
    assert assess.call_count == 1
    changed = deepcopy(result)
    changed['summary'] = '변조된 요약'
    changed.pop('seal')
    changed['seal'] = fingerprint(changed)
    with pytest.raises(ValueError, match='기간별 결과 표시'):
        exports(changed)
    assert assess.call_count == 2


def test_regional_forecast_export_replays_once_and_rejects_modified_rows(monkeypatch):
    state = respond(None, '울산 남구 2026년 1월부터 4월까지 보관 예측과 실제 PM2.5 오차 비교',
                    resources(), today='2026-11-10')
    result = state['result']
    assert result['document']['version'] == regional_forecast.VERSION
    build = Mock(wraps=regional_forecast.build)
    monkeypatch.setattr(regional_forecast, 'build', build)
    assert json.loads(exports(result)['json']) == result
    assert build.call_count == 1
    changed = deepcopy(result)
    changed['document']['daily'][0]['observed'] += 10
    with pytest.raises(ValueError, match='원자료 재생'):
        exports(changed)
    assert build.call_count == 2


def test_invalid_export_value_uses_the_original_input_error():
    with pytest.raises(ValueError, match='계산 결과'):
        exports(None)

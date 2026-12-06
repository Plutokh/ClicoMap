from copy import deepcopy

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.dashboard.incheon_iot_case import summarize
from clicomap.dashboard.policy_process_cases import load


def incheon():
    return next(case for case in load() if case['id'] == 'incheon_seogu_iot_2025')


def test_public_support_uses_paid_sites_and_excludes_annual_private_other():
    case = incheon()
    result = summarize(case)
    assert result['public_budget_krw'] == 590_400_000
    assert result['public_paid_krw'] == 583_794_000
    assert result['completed_sites'] == 132
    assert result['paid_per_completed_krw'] == pytest.approx(583_794_000 / 132)
    assert result['budget_share'] == pytest.approx(583_794_000 / 590_400_000)
    assert result['completion_share'] == pytest.approx(132 / 133)
    assert case['annual_ledger']['private_other_krw'] == 130_000_000


def test_inconsistent_source_counts_cannot_produce_a_funding_rate():
    case = deepcopy(incheon())
    case['sites']['준공·지급'] = 134
    with pytest.raises(ValueError, match='사업장 수'):
        summarize(case)


def test_public_case_shows_funding_and_names_unmeasured_effect_inputs():
    app = AppTest.from_string('from clicomap.dashboard.policy_process_cases import render\nrender()',
                              default_timeout=25).run()
    app.selectbox[0].set_value(incheon()).run()
    assert not app.exception
    assert [metric.value for metric in app.metric] == ['58,379.4만원', '132곳', '442.3만원']
    assert any('같은 배출구의 전후' in item.value for item in app.caption)
    assert any('민자·기타 130백만원' in item.value for item in app.caption)

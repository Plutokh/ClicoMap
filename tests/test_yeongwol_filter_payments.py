from copy import deepcopy

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.dashboard.policy_process_cases import load as load_cases
from clicomap.data_access.yeongwol_filter_payments import load, reconcile


def test_reconcile_public_payments_preserves_contract_and_maintenance_scopes():
    rows = load()['records']
    assert len(rows) == 8
    assert reconcile(rows) == {
        'totals': {'investment': 248_998_000, 'maintenance': 55_925_000},
        'by_contract_year': {2021: {'maintenance': 12_550_000}, 2022: {'maintenance': 23_481_000},
                             2023: {'investment': 248_998_000, 'maintenance': 11_996_000},
                             2024: {'maintenance': 7_898_000}},
    }
    work = next(row for row in rows if row['label'] == '집진기 교체 본공사')
    assert work['advance_krw'] == 143_740_000 and work['final_krw'] == 80_461_000


def test_duplicate_contract_and_inconsistent_payments_fail_without_invalidating_early_payment():
    rows = load()['records']
    with pytest.raises(ValueError, match='중복'):
        reconcile([*rows, rows[0]])
    changed = deepcopy(rows)
    changed[0]['paid_krw'] += 1
    with pytest.raises(ValueError, match='지급총액'):
        reconcile(changed)
    earlier_payment = next(row for row in rows if row['id'] == '202200213806')
    assert earlier_payment['payment_date_listed'] < earlier_payment['completed']


def test_app_shows_separate_totals_and_names_missing_stack_measurement():
    case = next(row for row in load_cases() if row['id'] == 'yeongwol_filter_payments_2021_2024')
    app = AppTest.from_string('from clicomap.dashboard.policy_process_cases import render\nrender()', default_timeout=30).run()
    app.selectbox[0].set_value(case).run()
    assert not app.exception
    assert [item.value for item in app.metric] == ['24,899.8만원', '5,592.5만원']
    assert any('배출구의 교체 전후 농도·유량' in item.value for item in app.caption)

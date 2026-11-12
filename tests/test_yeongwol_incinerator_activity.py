from copy import deepcopy

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.data_access.yeongwol_filter_payments import load as load_payments
from clicomap.data_access.yeongwol_incinerator_activity import compare_activity, load, project_cashflow, reconcile_outsourcing
from clicomap.dashboard.policy_process_cases import load as load_cases


def compare(rows):
    return compare_activity(rows, load_payments()['site_address'], '2023-10-28')


def test_public_reports_do_not_turn_no_reported_operation_into_filter_effect():
    summary = compare(load()['rows'])
    before, before_permit, work_year, after = summary['rows']
    assert [before['treated_tonnes'], before_permit['treated_tonnes'], work_year['treated_tonnes'], after['treated_tonnes']] == [6306, 5962.6, 5170.1, 0]
    assert [r['address_match'] for r in summary['rows']] == [False, False, True, True]
    assert work_year['phase'] == '공사 연도' and work_year['facility_cost_per_tonne_krw'] == pytest.approx(2_389_000_000/5170.1)
    assert after['reported_hours_per_day'] == 0 and after['maintenance_million_krw'] == 1400
    assert after['facility_cost_per_tonne_krw'] is None
    assert not summary['comparable_active_years']


def test_comparison_requires_a_positive_year_on_both_sides_with_same_reported_permit():
    rows = deepcopy(load()['rows'])
    rows[1]['address'] = rows[2]['address']
    rows[3].update(treated_tonnes=4000, reported_hours_per_day=16)
    assert not compare(rows)['comparable_active_years']
    rows[1]['permit_date_reported'] = rows[2]['permit_date_reported']
    assert compare(rows)['comparable_active_years']


def test_outsourcing_uses_installments_once_and_preserves_next_year_payment():
    contract = load()['outsourcing']
    assert contract['original_krw'] == 424_500_000
    assert reconcile_outsourcing(contract) == {
        'paid_krw': 254_700_000,
        'payments_by_month': {'2024-09': 43_820_590, '2024-10': 52_099_430, '2024-11': 27_422_760,
                              '2024-12': 24_151_980, '2025-01': 107_205_240},
    }
    altered = deepcopy(contract)
    altered['payments'][3]['cumulative_krw'] += 1
    with pytest.raises(ValueError, match='누계'):
        reconcile_outsourcing(altered)


def test_project_cashflow_links_all_contracts_and_uses_payments_instead_of_contract_dates():
    projects = load()['verified_projects']
    records = load_payments()['records']
    ledger = project_cashflow(records, projects)
    assert ledger['investment'] == {'2023-05': 12_926_000, '2023-06': 143_740_000, '2023-11': 92_332_000}
    assert sum(ledger['maintenance'].values()) == 55_925_000
    with pytest.raises(ValueError, match='계약번호'):
        project_cashflow(records, [*projects[:-1], projects[0]])


def test_case_exposes_treatment_and_outsourcing_under_separate_tabs():
    case = next(row for row in load_cases() if row['id'] == 'yeongwol_filter_payments_2021_2024')
    app = AppTest.from_string('from clicomap.dashboard.policy_process_cases import render\nrender()', default_timeout=30).run()
    app.selectbox[0].set_value(case).run()
    assert not app.exception
    assert [tab.label for tab in app.tabs] == ['실제 지급 시계열', '처리량·유지관리비', '외부 위탁 지급', '지급 내역과 출처']
    assert any('처리량 0톤' in row.value and '1,400백만원' in row.value for row in app.caption)
    assert any('지급 254.7백만원' in row.value for row in app.caption)

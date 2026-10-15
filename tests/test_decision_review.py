"""Decision gates use declared public outlay, not savings, missing zeros or confidence."""
from copy import deepcopy
from dataclasses import asdict
import csv
import io
import json

import pandas as pd
import pytest

from clicomap.planning.contracts import PlanningInputs
from clicomap.planning.decision_review import defaults, evaluate_review, restriction_days
from clicomap.planning.documents import dumps, fingerprint, make_document, parse_document, is_stale
from clicomap.planning.drafts import new_draft
from clicomap.planning.economics import empty_economics
from clicomap.planning.impact import model_request
from clicomap.planning.service import evaluate_plan
from clicomap.planning.validation import validate_draft
from clicomap.reporting.decision_review import review_html, review_csv
from clicomap.reporting.project_report import report_html
from clicomap.reporting.detailed_report import detailed_report_html
from clicomap.scenarios.regional import PolicyScenario


@pytest.fixture
def decision_case():
    codes = ('11110', '11140')
    capss = pd.DataFrame(dict(sgg_code=codes, sector=['도로이동오염원']*2, year=[2023]*2, nox_tpy=[3650., 7300.]))
    edges = pd.DataFrame(dict(source_sgg=codes, receptor_sgg=codes[::-1], distance_km=[10.]*2,
        bearing_deg=[90., 270.], adjacent=[False]*2))
    inputs = PlanningInputs(codes, {'response_model': 'test-decision'}, capss, edges)
    draft = new_draft('emissions', codes[0], project_kind='short_term')
    draft.update(start='2025-01-01', end='2025-01-07', year=2025, b_enabled=True)
    for plan, compliance in (('A', .8), ('B', .7)):
        draft['plans'][plan] = [asdict(PolicyScenario('vehicle_restriction', (codes[0],),
            draft['start'], draft['end'], 50., effect_mode='temporary', compliance_fraction=compliance,
            target_group='test fleet'))]
    draft['decision_review'] = defaults()
    draft['decision_review'].update(budget_million_krw=100., budget_outlay={'A': 100., 'B': 101.},
        minimum_reduction_tonnes=25., max_restriction_days=7, decision_difference_tonnes=3.5,
        constraint_source='test public budget and operational limit')
    return draft, inputs


def test_hand_calculated_gates_inclusive_limits_and_unchanged_model(decision_case):
    draft, inputs = decision_case
    original = deepcopy(draft)
    calc = evaluate_plan(draft, inputs)
    result = calc['decision_review_result']
    a, b = result['plans']
    assert a['reduction_tonnes'] == pytest.approx(28.)
    assert b['reduction_tonnes'] == pytest.approx(24.5)
    assert [r['status'] for r in a['checks']] == ['pass']*3
    assert [r['status'] for r in b['checks']] == ['fail', 'fail', 'pass']
    assert (a['status'], b['status']) == ('pass', 'fail')
    assert result['difference_b_minus_a_tonnes'] == pytest.approx(-3.5)
    assert result['distinction'] == 'within_threshold'
    assert a['avoided_cases'] is None
    without = deepcopy(draft)
    without.pop('decision_review')
    plain = evaluate_plan(without, inputs)
    assert calc['records'] == plain['records']
    assert model_request(calc)['request_hash'] == model_request(plain)['request_hash']
    assert draft == original


def test_private_gross_cost_and_large_savings_do_not_make_public_budget_pass(decision_case):
    draft, inputs = decision_case
    draft['decision_review']['budget_outlay'] = {'A': None, 'B': 0.}
    economics = empty_economics()
    economics.update(enabled=True, discount_pct=90.)
    economics['plans'] = {p: dict(investment=200., operating=10., savings=999., disruption=0.) for p in ('A', 'B')}
    draft['decision_support'] = dict(version=1, economics=economics)
    a, b = evaluate_plan(draft, inputs)['decision_review_result']['plans']
    assert a['gross_cost_million_krw'] == 210.
    assert a['budget_outlay_million_krw'] is None and a['checks'][0]['status'] == 'unknown'
    assert a['status'] == 'unknown'
    assert b['budget_outlay_million_krw'] == 0. and b['checks'][0]['status'] == 'pass'
    assert b['status'] == 'fail'  # Fails the independent minimum reduction.


def test_fiscal_budget_auto_uses_undiscounted_outlay_but_mixed_cost_does_not(monkeypatch, decision_case):
    draft, inputs = decision_case
    calc = evaluate_plan(draft, inputs)
    calc['input']['decision_review']['budget_outlay'] = {'A': None, 'B': None}
    monkeypatch.setattr('clicomap.planning.decision_review.compare_costs', lambda *_: [
        dict(plan='A', complete=True, cost_perspective='fiscal', total_cost=110., present_cost=1., total_savings=999.),
        dict(plan='B', complete=True, cost_perspective='mixed', total_cost=1.)])
    a, b = evaluate_review(calc)['plans']
    assert a['budget_basis'] == 'fiscal_cost_assumptions'
    assert a['budget_outlay_million_krw'] == 110. and a['checks'][0]['status'] == 'fail'
    assert b['budget_basis'] == 'unavailable' and b['checks'][0]['status'] == 'unknown'


def test_actual_ev_subsidy_budget_uses_gross_spending_even_when_discounted_cost_is_lower(decision_case):
    from clicomap.planning.ev_subsidies import default_profile
    from clicomap.planning.activity_costs import region_defaults
    from clicomap.planning.economics import compare_costs
    _, inputs = decision_case
    draft = new_draft('emissions', '11110', project_kind='long_term')
    draft.update(year=2025, end_year=2026)
    draft['plans']['A'] = [asdict(PolicyScenario('ev_transition', ('11110',),
        '2026-01-01', '2026-12-31', 10.))]
    profile = default_profile()
    profile['regions']['11110'] = {**region_defaults(0), 'vehicles': 100.}
    profile['ev_subsidy'].update(national=1., local=1., source='synthetic support amounts')
    economics = empty_economics()
    economics.update(enabled=True, discount_pct=50., activity=profile)
    draft['decision_support'] = dict(version=1, economics=economics)
    draft['decision_review'] = defaults()
    draft['decision_review'].update(budget_million_krw=15., constraint_source='synthetic public budget')
    calc = evaluate_plan(draft, inputs)
    cost = compare_costs(draft, calc)[0]
    assert cost['present_cost'] == pytest.approx(20./1.5)
    a = calc['decision_review_result']['plans'][0]
    assert a['budget_outlay_million_krw'] == 20. and a['checks'][0]['status'] == 'fail'


def test_zip_preserves_decision_result_and_input_binding(decision_case, tmp_path):
    from types import SimpleNamespace
    from zipfile import ZipFile
    from clicomap.reporting.daily_download import daily_download
    draft, inputs = decision_case
    calc = evaluate_plan(draft, inputs)
    bundle = daily_download(calc, inputs, {c:c for c in inputs.codes},
        SimpleNamespace(output_path=lambda _: tmp_path))
    with ZipFile(io.BytesIO(bundle['data'])) as archive:
        metadata = json.loads(archive.read('calculation.json'))
    assert metadata['decision_review_result'] == calc['decision_review_result']
    assert metadata['decision_review_hash'] == calc['decision_review_hash']
    assert metadata['input_hash'] == calc['input_hash']


def test_restriction_calendar_union_scope_zero_compliance_and_effective_start(decision_case):
    draft, _ = decision_case
    first = draft['plans']['A'][0]
    first.update(active_dates=['2025-01-02', '2025-01-03'], compliance_fraction=0., start_date='2025-01-02')
    overlapping = deepcopy(first)
    overlapping.update(active_dates=['2025-01-02', '2025-01-04'])
    foreign = deepcopy(first)
    foreign['targets'] = ['11140']
    draft['plans']['A'] = [first, overlapping, foreign]
    assert restriction_days(draft, 'A') == 3
    draft['start'], draft['end'] = '2025-01-03', '2025-01-03'
    assert restriction_days(draft, 'A') == 1


def test_no_constraints_single_plan_and_unknown_difference(decision_case):
    draft, inputs = decision_case
    draft['b_enabled'] = False
    draft['decision_review'] = defaults()
    result = evaluate_plan(draft, inputs)['decision_review_result']
    assert len(result['plans']) == 1 and result['plans'][0]['status'] == 'not_set'
    draft['decision_review'].update(decision_difference_tonnes=0., constraint_source='test threshold')
    assert evaluate_plan(draft, inputs)['decision_review_result']['distinction'] == 'unknown'


@pytest.mark.parametrize('bad', [-1, True, float('inf'), float('nan'), '100'])
def test_invalid_constraints_rejected(decision_case, bad):
    draft, inputs = decision_case
    draft['decision_review']['budget_million_krw'] = bad
    with pytest.raises(ValueError):
        validate_draft(draft, inputs.codes, [])


@pytest.mark.parametrize('fault', ['unknown_field', 'version', 'days', 'source', 'notes_source', 'outlay_shape'])
def test_schema_sources_and_integer_days_checked(decision_case, fault):
    draft, inputs = decision_case
    config = draft['decision_review']
    if fault == 'unknown_field': config['new'] = 1
    elif fault == 'version': config['version'] = True
    elif fault == 'days': config['max_restriction_days'] = 1.5
    elif fault == 'source': config['constraint_source'] = ''
    elif fault == 'notes_source': config['nonmonetary']['A'] = 'possible noise benefit'
    elif fault == 'outlay_shape': config['budget_outlay'].pop('B')
    with pytest.raises(ValueError):
        validate_draft(draft, inputs.codes, [])


def test_saved_review_replay_tamper_staleness_and_exports(decision_case):
    draft, inputs = decision_case
    draft['decision_review'].update(nonmonetary={'A': '<script>noise</script>', 'B': '=badformula'},
        nonmonetary_source='test nonmonetary source')
    calc = evaluate_plan(draft, inputs)
    document = make_document(draft)
    document['calculation'] = calc
    restored, _ = parse_document(dumps(document), inputs.codes, [])
    assert dumps(restored['calculation']) == dumps(calc)
    tampered = json.loads(dumps(document))
    tampered['calculation']['decision_review_result']['plans'][0]['status'] = 'fail'
    tampered['calculation']['decision_review_hash'] = fingerprint(tampered['calculation']['decision_review_result'])
    with pytest.raises(ValueError, match='판단 조건'):
        parse_document(dumps(tampered), inputs.codes, [])
    draft['decision_review']['budget_million_krw'] += 1
    assert is_stale(calc, draft, inputs.versions)
    html = review_html(calc)
    assert '&lt;script&gt;' in html and '<script>' not in html
    assert '0원으로 간주' in html and '최소 구별 차이 이하' in html
    rows = list(csv.DictReader(io.StringIO(review_csv(calc).decode('utf-8-sig'))))
    assert len(rows) == 6 and rows[-1]['nonmonetary'] == "'=badformula"
    assert rows[0]['distinction'] == 'within_threshold'
    names = {c: c for c in inputs.codes}
    assert '이 결과가 나온 과정' in report_html(calc, names)
    assert '예산·운영 제약과 비금전 결과' in detailed_report_html(calc, names)


def test_orphan_review_result_rejected(decision_case):
    draft, inputs = decision_case
    calc = evaluate_plan(draft, inputs)
    draft.pop('decision_review')
    plain = evaluate_plan(draft, inputs)
    plain['decision_review_result'] = calc['decision_review_result']
    document = make_document(draft)
    document['calculation'] = plain
    with pytest.raises(ValueError, match='대응하는 입력'):
        parse_document(dumps(document), inputs.codes, [])


def test_rehashed_boolean_result_cannot_impersonate_a_numeric_one(decision_case):
    draft, inputs = decision_case
    draft['decision_review']['budget_outlay']['A'] = 1.
    calc = evaluate_plan(draft, inputs)
    # Python compares True == 1.0, but the displayed/stored JSON must stay numeric.
    calc['decision_review_result']['plans'][0]['budget_outlay_million_krw'] = True
    calc['decision_review_hash'] = fingerprint(calc['decision_review_result'])
    with pytest.raises(ValueError, match='판단 조건'):
        parse_document(dumps(make_document(draft, calc)), inputs.codes, [])

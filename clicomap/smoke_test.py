"""Offline smoke checks for current observations and policy comparisons.

The preserved synthetic fixture checks compatibility, not real policy efficacy.
No live APIs or changes to research models and source data are required.
"""
import json
import sys
import traceback
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')


def planning_samples():
    import pandas as pd
    from clicomap.planning.contracts import PlanningInputs
    from clicomap.scenarios.response_curve import RegionalResponseCurve
    fixture = json.loads((ROOT / 'tests/fixtures/planning_before_refactor.json').read_text(encoding='utf-8'))
    inputs = PlanningInputs(tuple(fixture['codes']), deepcopy(fixture['cases'][0]['snapshot']['versions']),
        pd.DataFrame(fixture['capss']), pd.DataFrame(fixture['edges']),
        curve=RegionalResponseCurve(deepcopy(fixture['curve'])))
    return fixture, inputs


def test_observed_coverage():
    import pandas as pd
    from clicomap.utils.data_loader import aggregate_observed_annual, load_sgg_geojson
    geo = load_sgg_geojson().iloc[:2]
    daily = pd.DataFrame({'sgg_code': [geo.sgg_code.iloc[0]], 'date': pd.to_datetime(['2024-01-01']), 'pm25': [0.]})
    result = aggregate_observed_annual(daily, geo)
    assert result.pm25.iloc[0] == 0 and pd.isna(result.pm25.iloc[1])
    assert result.expected_days.iloc[0] == 366 and result.valid_days.iloc[0] == 1


def test_policy_service():
    from clicomap.planning.service import evaluate_plan
    fixture, inputs = planning_samples()
    for case in fixture['cases']:
        result = evaluate_plan(deepcopy(case['draft']), inputs)
        assert result['records'] == case['snapshot']['records'], case['kind']
        assert result.get('series') == case['snapshot'].get('series'), case['kind']
        assert result['policy_effect_validated'] is False


def test_documents_and_reports():
    from clicomap.planning.documents import make_document, parse_document, dumps
    from clicomap.planning.service import evaluate_plan
    from clicomap.reporting.project_report import report_html
    from clicomap.reporting.detailed_report import detailed_report_html
    from clicomap.reporting.project_export import regional_results_csv
    fixture, inputs = planning_samples()
    for case in fixture['cases']:
        result = evaluate_plan(deepcopy(case['draft']), inputs)
        document = make_document(case['draft'], result)
        assert parse_document(dumps(document), inputs.codes, inputs.curve.bundle['receptor_ids'])[0] == document
        assert '<html' in report_html(result, fixture['names'])
        assert '<html' in detailed_report_html(result, fixture['names'])
        assert regional_results_csv(result, fixture['names'])


def test_geojson():
    from clicomap.utils.data_loader import load_sgg_geojson
    from clicomap.mock.sgg_list import get_sgg_df
    assert set(load_sgg_geojson().sgg_code) == set(get_sgg_df().sgg_code)
    assert len(load_sgg_geojson()) == 250


def test_map_selection_event():
    from clicomap.dashboard.map_layer import _selected_sgg_from_event
    assert _selected_sgg_from_event({'selection': {'points': [{'location': '43750'}]}}) == '43750'
    assert _selected_sgg_from_event({'selection': {'points': [{'customdata': ['47130']} ]}}) == '47130'
    assert _selected_sgg_from_event({'selection': {'points': []}}) is None


def test_observed_map():
    import pandas as pd
    from clicomap.dashboard.data_explorer import complete_map_frame, build_map
    from clicomap.utils.data_loader import load_sgg_geojson
    geo = load_sgg_geojson()
    frame = complete_map_frame(geo, pd.DataFrame({'sgg_code': [geo.sgg_code.iloc[0]], 'year': [2024], 'pm25': [0.]}), 2024, 'Historical')
    features = json.loads(build_map(geo, frame, 'Historical').to_json())['layers'][0]['data']['features']
    assert len(features) == 250
    assert sum(f['properties']['available'] for f in features) == 1


if __name__ == '__main__':
    try:
        for check in (test_observed_coverage, test_policy_service, test_documents_and_reports,
                      test_geojson, test_map_selection_event, test_observed_map):
            check()
            print(f'PASS {check.__name__}')
        print('All 6 current-flow smoke checks passed.')
    except Exception:
        traceback.print_exc()
        sys.exit(1)

"""Offline real-input Streamlit journeys; no product or research inputs are changed.

Every selected region uses the public editor, save/calculate buttons, dialog,
and JSON import. Only live API credential lookup is disabled, and the uploader
is supplied the exact bytes just saved. Test budget amounts are explicitly
labelled synthetic and never used as evidence of actual policy costs.
"""
from __future__ import annotations
import argparse
from copy import deepcopy
from datetime import datetime, timezone
from io import BytesIO
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--shard', type=int, default=0)
    parser.add_argument('--shards', type=int, default=1)
    parser.add_argument('--limit', type=int)
    args = parser.parse_args()
    if not 0 <= args.shard < args.shards:
        parser.error('shard must be within shards')
    args.output.mkdir(parents=True, exist_ok=True)
    temp = args.output / f'temp-{args.shard}'
    temp.mkdir(exist_ok=True)
    os.environ.update(TEMP=str(temp.resolve()), TMP=str(temp.resolve()),
        CLICOMAP_DATA_ROOT=str(ROOT / 'clicomap/data'),
        CLICOMAP_OUTPUT_ROOT=str((args.output / f'exports-{args.shard}').resolve()))
    import pandas as pd
    import streamlit as st
    from streamlit.testing.v1 import AppTest
    from clicomap.dashboard import planning_data, current_air, official_forecast
    from clicomap.planning.documents import document_for_save, dumps, parse_document, is_stale
    from clicomap.planning.policy_readiness import assess_targets
    from clicomap.reporting.project_export import regional_results_csv, project_series_csv
    from clicomap.reporting.project_report import report_html
    from clicomap.data_access.population import population_context
    current_air.get_api_key = lambda: ''
    official_forecast.get_api_key = lambda: ''
    logging.getLogger('streamlit').setLevel(logging.ERROR)
    geo, capss, edges, _ = planning_data.load_inputs()
    names = dict(zip(geo.sgg_code, geo.sido_name + ' ' + geo.sgg_short_name))
    codes = geo.sgg_code.tolist()
    context = planning_data.load_target_context()
    output = args.output / f'journeys-{args.shard}.jsonl'
    completed = {json.loads(line)['region'] for line in output.read_text(encoding='utf-8').splitlines()} if output.exists() else set()
    selected = codes[args.shard::args.shards]
    if args.limit:
        selected = selected[:args.limit]
    manifest = dict(started_at=datetime.now(timezone.utc).isoformat(),
        commit=subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
        regions=selected, shard=args.shard, shards=args.shards,
        data_versions=planning_data.data_versions('emissions', None),
        isolation='Real production geography/inventory/population/observations/history. Live API keys disabled. Synthetic budget costs explicitly labelled.',
        coverage='NOx default action input; persistent EV, temporary vehicle restriction; industrial availability/save/calculation when supported; independent A/B, JSON import, CSV/HTML generation, stale state, history dialog, budget search/transfer, mode retention.',
        exclusions='Not 250 physical-browser sessions; no claim of all pollutants, all dates, live APIs, JS playback, or browser download completion.')
    (args.output / f'manifest-{args.shard}.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    original_uploader = st.file_uploader
    for index, code in enumerate(selected):
        if code in completed:
            continue
        row = dict(region=code, name=names[code], steps=[], modes={})
        app = AppTest.from_file(str(ROOT / 'clicomap/app.py'), default_timeout=150)

        def step(label, event=None, expected_errors=False):
            before = time.perf_counter()
            (event if event is not None else app).run()
            errors = [e.value for e in app.error]
            exceptions = [e.message for e in app.exception]
            row['steps'].append(dict(step=label, seconds=round(time.perf_counter()-before, 4), errors=errors, exceptions=exceptions))
            if exceptions or errors and not expected_errors:
                raise AssertionError(f'{label}: exceptions={exceptions}, errors={errors}')

        def click(key, label=None):
            button = app.button(key=key)
            assert not button.disabled, f'{key} unexpectedly disabled'
            step(label or key, button.click())

        try:
            step('first_visit')
            if code != app.selectbox(key='pw_region').value:
                step('select_region', app.selectbox(key='pw_region').set_value(code))
            for mode, ordinary, industry in [('long_term', '전기차 전환', '사업장 저감시설 도입'),
                                              ('short_term', '차량 2부제', '사업장 일시 가동제한')]:
                if app.radio(key='pw_mode').value != mode:
                    step('switch_' + mode, app.radio(key='pw_mode').set_value(mode))
                    step('select_region_' + mode, app.selectbox(key='pw_region').set_value(code))
                detail = row['modes'][mode] = dict()
                draft = deepcopy(app.session_state['planning_documents'][mode]['draft'])
                detail['defaults'] = draft
                p = population_context(code)
                representative = draft['assessment']['representative']
                assert representative['population_context']['region'] == code
                assert representative['population'] == p['age65']
                detail['population_matches_region'] = True
                if mode == 'short_term':
                    detail['acute_population_matches_region'] = draft['acute_health']['population'] == p['total']

                step(mode + '_select_industry', app.selectbox(key=mode+'_rp_kind').set_value(industry))
                step(mode + '_industry_amount', app.number_input(key=mode+'_rp_action_amount').set_value(25.))
                readiness = assess_targets(capss, [code], 2023, 'industrial_control', 'NOx', context)[0]
                detail['industry_status'] = readiness['status']
                detail['industry_save_disabled'] = app.button(key=mode+'_rp_submit').disabled
                assert detail['industry_save_disabled'] == (readiness['status'] in ('missing', 'invalid', 'conflict'))
                if not detail['industry_save_disabled']:
                    click(mode+'_rp_submit', mode+'_save_industry')
                    click('pw_calculate', mode+'_calculate_industry')
                    detail['industry_calculated'] = True
                    click('delete_regional_policies_0', mode+'_remove_industry')
                step(mode + '_select_road', app.selectbox(key=mode+'_rp_kind').set_value(ordinary))
                step(mode + '_amount_A', app.number_input(key=mode+'_rp_action_amount').set_value(25. if mode=='long_term' else 50.))
                click(mode+'_rp_submit', mode+'_save_A')
                a_policy = deepcopy(app.session_state['planning_documents'][mode]['draft']['plans']['A'])
                click('pw_new_B', mode+'_new_B_without_copy')
                step(mode + '_amount_B', app.number_input(key=mode+'_rp_action_amount').set_value(50. if mode=='long_term' else 100.))
                click(mode+'_rp_submit', mode+'_save_B')
                click('pw_calculate', mode+'_compare_AB')
                document = deepcopy(app.session_state['planning_documents'][mode])
                calc = document['calculation']
                assert document['draft']['plans']['A'] == a_policy
                assert len(calc['records']) == 500
                local = {r['plan']: r for r in calc['records'] if r['region'] == code}
                assert local['A']['reduction_tonnes'] > 0
                assert abs(local['B']['reduction_tonnes'] / local['A']['reduction_tonnes'] - 2) < 1e-9
                detail.update(a_reduction_tonnes=local['A']['reduction_tonnes'], b_reduction_tonnes=local['B']['reduction_tonnes'],
                    ab_independent=True, calculation_regions=len({r['region'] for r in calc['records']}),
                    policy_effect_validated=calc['policy_effect_validated'],
                    health_model=calc.get('impact', {}).get('concentration', {}))
                csv = pd.read_csv(BytesIO(regional_results_csv(calc, names)), dtype={'region':str})
                series = pd.read_csv(BytesIO(project_series_csv(calc)))
                assert len(csv) == 500 and len(series) > 0
                html = report_html(calc, names)
                assert names[code] in html
                detail['export_generation'] = dict(csv_rows=len(csv), local_series_rows=len(series), html_bytes=len(html.encode()))
                raw = dumps(document_for_save(document))
                reopened, _ = parse_document(raw, codes, [])
                assert dumps(reopened['calculation']) == dumps(calc)
                st.file_uploader = lambda *a, **k: SimpleNamespace(getvalue=lambda: raw.encode('utf-8'))
                try:
                    step(mode+'_choose_saved_json')
                    click('pw_import', mode+'_import_saved_json')
                    assert dumps(app.session_state['planning_documents'][mode]['calculation']) == dumps(calc)
                finally:
                    st.file_uploader = original_uploader
                detail['json_import_keeps_calculation'] = True
                click('pw_history_replay_open', mode+'_open_history')
                detail['history_cases'] = [dict(key=s.key, options=s.options) for s in app.selectbox if s.key and ('history_case' in s.key or 'policy_event' in s.key)]
                detail['history_notices'] = [i.value for i in app.info]
                click('pw_past_evidence_close', mode+'_close_history')
                # Tab state has no AppTest tab-selection API; use the same documented
                # Streamlit widget state that the browser's tab selection submits.
                app.session_state['planning_purpose_'+mode] = '예산 내 정책 찾기'
                step(mode+'_open_budget_tab')
                if mode == 'long_term':
                    # The untouched default includes industry: exercise its missing-data
                    # message first, then explicitly choose the supported EV-only flow.
                    app.number_input(key='lt_budget').set_value(100.)
                    app.number_input(key='lt_cost_ev_transition').set_value(200.)
                    app.number_input(key='lt_cost_industrial_control').set_value(200.)
                    app.text_input(key='lt_source').set_value('UI 검수용 합성 비용; 실제 집행비 근거 아님')
                    submit = next(b for b in app.button if b.label=='예산 내 후보 찾기')
                    step(mode+'_budget_default_types', submit.click())
                    detail['budget_default_types_has_result'] = 'lt_result' in app.session_state
                    detail['budget_default_types_warnings'] = [w.value for w in app.warning]
                    app.multiselect(key='lt_kinds').set_value(['ev_transition'])
                    submit = next(b for b in app.button if b.label=='예산 내 후보 찾기')
                    step(mode+'_budget_ev_only', submit.click())
                    assert 'lt_result' in app.session_state
                    app.radio(key='lt_destination').set_value('B')
                    step(mode+'_budget_choose_B')
                    click('lt_apply', mode+'_budget_apply_B')
                else:
                    for key, value in [('cx_budget',100.), ('cx_days',3), ('cx_target',0.),
                        ('cx_cost_setup',2.), ('cx_cost_per_day',1.), ('cx_cost_per_compliance_day',2.)]:
                        app.number_input(key=key).set_value(value)
                    app.text_area(key='cx_source').set_value('UI 검수용 합성 비용; 실제 집행비 근거 아님')
                    click('cx_search', mode+'_budget_search')
                    assert app.session_state['cx_result']['feasible_count'] > 0
                    detail['budget_candidate_count'] = len(app.session_state['cx_result']['candidates'])
                    # Short-term pair application deliberately replaces both alternatives.
                    click('cx_apply', mode+'_budget_apply_pair')
                updated = app.session_state['planning_documents'][mode]
                assert is_stale(updated['calculation'], updated['draft'], planning_data.data_versions('emissions', None))
                assert app.button(key='pw_prepare_daily').disabled
                detail['stale_export_guard'] = True
                if mode == 'long_term':
                    assert dumps(updated['draft']['plans']['A']) == dumps(a_policy)
                    detail['budget_apply_B_preserves_A'] = True
                detail['status'] = 'passed'
            short_snapshot = dumps(app.session_state['planning_documents']['short_term'])
            step('return_long_term', app.radio(key='pw_mode').set_value('long_term'))
            step('return_short_term', app.radio(key='pw_mode').set_value('short_term'))
            assert dumps(app.session_state['planning_documents']['short_term']) == short_snapshot
            row['mode_retention'] = True
            row['status'] = 'passed'
        except Exception as exc:
            row['status'] = 'failed'
            row['failure'] = f'{type(exc).__name__}: {exc}'
            row['traceback'] = traceback.format_exc()
        finally:
            st.file_uploader = original_uploader
        row['total_seconds'] = round(sum(s['seconds'] for s in row['steps']), 3)
        with output.open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(row, ensure_ascii=False, default=str) + '\n')
        print(f'{index+1}/{len(selected)} {code} {row["status"]} {row["total_seconds"]}s {row.get("failure", "")}', flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

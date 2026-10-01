"""Time boundaries, paired arithmetic, zero semantics and blocked live forecasts."""
from copy import deepcopy
import json

import numpy as np
import pandas as pd
import pytest

from clicomap.emissions_forecast import data, models, evaluation as ev, service


@pytest.fixture(scope='module')
def source():
    rows = []
    for unit in ['1호기', '2호기']:
        for i, t in enumerate(pd.period_range('2016-01', '2025-06', freq='M')):
            load = 0. if i % 19 == 0 else .5 + .2*np.sin(2*np.pi*t.month/12)
            mwh = load*500*t.days_in_month*24
            for species, rate in [('NOx', .001), ('SOx', .002)]:
                rows.append(dict(plant_id='taean', unit_id=unit, month=str(t), pollutant=species,
                    generation_mwh=mwh, emissions_t=mwh*rate, capacity_mw=500., days=t.days_in_month,
                    load_fraction=load, activity_status='reported_positive' if load else 'reported_zero',
                    mass_status='reported_positive' if load else 'zero_cause_unconfirmed'))
    return data.prepare(pd.DataFrame(rows), data.protocol())


@pytest.fixture(scope='module')
def cases(source):
    return models.training_cases(models.generation_panel(source), data.protocol())


@pytest.mark.parametrize('value', ['2024-1','2024-13',None,'2024-01-01'])
def test_month_contract(value):
    with pytest.raises(ValueError): data.month(value)


def test_availability_boundary_and_no_invented_vintage(source):
    h = data.available(source, '2024-01')
    assert h.month.max() == '2023-09'
    assert h.published_at.isna().all() and h.first_received_at.isna().all()
    assert not h.availability_verified.any()
    c = models.context(models.generation_panel(source), '1호기', '2024-02', data.protocol())
    assert c['issued_month'] == '2024-01' and c['training_end'] == '2023-09'
    assert c['hours'] == 29*24


@pytest.mark.parametrize('kind', ['duplicate','quantity','scope','disagree'])
def test_source_rejects_ambiguous_rows(source, kind):
    x = source.copy()
    if kind == 'duplicate': x = pd.concat([x,x.iloc[:1]])
    if kind == 'quantity': x.loc[0,'emissions_t'] = np.inf
    if kind == 'scope': x.loc[0,'plant_id'] = 'unknown'
    if kind == 'disagree': x.loc[0,'generation_mwh'] = 123
    with pytest.raises(ValueError): data.prepare(x, data.protocol())


def test_future_source_changes_cannot_change_prediction(source, cases):
    p = data.protocol()
    g,e,ledger = models.run_months(source, cases, ['2024-01'], p)
    changed = source.copy()
    mask = changed.month.gt('2023-08')
    changed.loc[mask,'generation_mwh'] *= .1
    changed.loc[mask,'emissions_t'] *= 4
    changed.loc[mask,'load_fraction'] *= .1
    c2 = models.training_cases(models.generation_panel(changed), p)
    g2,e2,_ = models.run_months(changed,c2,['2024-01'],p)
    pd.testing.assert_series_equal(g.predicted_mwh, g2.predicted_mwh)
    pd.testing.assert_series_equal(e.predicted_t, e2.predicted_t)
    assert len(ledger) == 30 and ledger.status.eq('not_predicted').sum() == 24
    assert not e.conditional_t.equals(e2.conditional_t)
    # Generation and intensity signed error components exactly reconstruct total error.
    assert np.allclose(e.generation_error_component_t+e.intensity_error_component_t, e.predicted_t-e.observed_t)
    assert np.allclose(e.conditional_t, e.observed_t)
    assert np.allclose(e.predicted_t, e.generation_mwh*e.rate_t_per_mwh)


def test_zero_generation_is_a_label_but_unknown_mass_zero_is_not_scored(source, cases):
    assert any(c['observed_load'] == 0 for c in cases)
    zero = next(c['target_month'] for c in cases if c['observed_load'] == 0 and c['target_month'] >= '2023-01')
    g,e,ledger = models.run_months(source,cases,[zero],data.protocol())
    assert g.observed_mwh.eq(0).all()
    assert e.observed_t.isna().all()
    assert ledger[ledger.kind.eq('NOx') & ledger.unit_id.eq('1호기')].status.iloc[0] == 'unscored'


def test_selection_uses_development_only_and_fixed_tie_break():
    rows = [dict(unit_id=u, target_month=t, model=m, observed_mwh=100., predicted_mwh=100.)
            for u in ['1호기','2호기'] for t in ['2021-01','2024-01'] for m in data.MODELS]
    x = pd.DataFrame(rows)
    x.loc[x.target_month.eq('2024-01') & x.model.eq('recent_24'),'predicted_mwh'] = 999999.
    selected,_ = ev.select_generation(x,data.protocol())
    assert selected == 'recent_24'
    with pytest.raises(ValueError): ev.select_generation(x.iloc[1:],data.protocol())


def test_metrics_hand_calculation_and_equal_unit_mae():
    x = pd.DataFrame(dict(unit_id=['A','A','B'],target_month=['2024-01','2024-02','2024-01'],
                         actual=[10.,20.,30.], predicted=[12.,16.,40.]))
    score = ev.metrics(x,'predicted','actual')
    assert score['mae'] == 6.5  # ((2+4)/2 + 10)/2
    assert score['wape_pct'] == pytest.approx(100*16/60)
    assert score['bias_pct'] == pytest.approx(100*8/60)


def residuals():
    return pd.DataFrame([dict(unit_id='1호기',pollutant=species,model='recent_24',target_month=str(t),
        issued_month=str(t-1),predicted_t=110.,conditional_t=105.,observed_t=100.,uniform_t=100.)
        for species in ['NOx','SOx'] for t in pd.period_range('2018-01','2025-06',freq='M')])


def test_intervals_use_only_delayed_past_residuals():
    x = residuals()
    before = ev.add_intervals(x, data.protocol())
    x.loc[x.target_month.gt('2023-08'),'observed_t'] = 999999.
    after = ev.add_intervals(x, data.protocol())
    columns = ['lower_t','upper_t','calibration_months','calibration_end']
    pd.testing.assert_frame_equal(before[before.target_month.eq('2024-01')][columns],
                                  after[after.target_month.eq('2024-01')][columns])
    row = before[before.target_month.eq('2024-01')].iloc[0]
    assert row.lower_t == 100. and row.upper_t == 120. and row.calibration_months == 36
    assert before.iloc[0].calibration_months == 0 and pd.isna(before.iloc[0].lower_t)


def bundle():
    return dict(predictions=residuals(),selection=dict(model='recent_24'), manifest_sha256='b'*64,
                summary=dict(source=dict(sha256='a'*64)))


def preview(source, **kw):
    values = dict(issued='2023-12',unit='1호기',generation_mwh=500*31*24*.5,
                  plan_date='2023-12-01',research=True)
    values.update(kw)
    return service.plan_preview(source,data.protocol(),bundle(),**values)


def test_plan_preview_uses_past_rate_and_conditional_residuals(source):
    result = preview(source)
    assert result['status'] == 'research_only' and not result['approved']
    assert result['target_month'] == '2024-01'
    assert result['rows'][0]['estimated_t'] == pytest.approx(186.)
    assert result['rows'][1]['estimated_t'] == pytest.approx(372.)
    assert result['rows'][0]['calibration_end'] == '2023-08'
    future = source.copy()
    future.loc[future.month.gt('2023-08'),'emissions_t'] *= 9
    assert preview(future) == result


@pytest.mark.parametrize('kw', [dict(research=False),dict(issued='2026-10'),
    dict(generation_mwh=0.),dict(generation_mwh=float('nan')),dict(generation_mwh=float('inf')),
    dict(generation_mwh=-1.),dict(generation_mwh=500*31*24*1.1),dict(generation_mwh=1.),
    dict(plan_date='2023-12-02'),dict(plan_date='2023-99-00')])
def test_unsafe_or_unavailable_plan_has_no_numbers(source,kw):
    result = preview(source,**kw)
    assert result['status'] == 'blocked' and result['rows'] == []


def test_live_readiness_identifies_exact_missing_month(source):
    r = service.readiness(source,data.protocol(),'2026-10')
    assert not r['approved'] and r['required_source_month'] == '2026-06'
    assert r['latest_source_month'] == '2025-06' and len(r['reasons']) == 3


def test_release_gates_count_missing_units_in_denominator(source,cases):
    p = data.protocol()
    p['diagnostic_period'] = '2024-01/2024-01'
    g,e,l = models.run_months(source,cases,['2024-01'],p)
    e = ev.add_intervals(e,p)
    scores,_,_ = ev.score_emissions(e,'recent_24',p)
    gates = ev.release_gates(scores,e,l,'recent_24',p)
    assert all(r['scored_coverage_pct'] == 20. for r in gates)
    assert all(not r['production_approved'] and not r['pilot_approved'] for r in gates)
    assert all('scored_coverage_limit' in r['reasons'] for r in gates)
    with pytest.raises(ValueError): ev.release_gates(scores,e,l.iloc[:-1],'recent_24',p)


def test_bundle_rejects_changed_code_and_artifact(tmp_path,monkeypatch):
    monkeypatch.setattr(service,'ROOT',tmp_path)
    directory=tmp_path/'tmp'/'run'
    directory.mkdir(parents=True)
    manifest=dict(input_sha256={},artifacts={})
    path=directory/'manifest.json'
    path.write_text(json.dumps(manifest),encoding='utf-8')
    with pytest.raises(ValueError,match='version differs'): service.load_bundle(directory)
    manifest['input_sha256']=data.input_hashes()
    path.write_text(json.dumps(manifest),encoding='utf-8')
    with pytest.raises(ValueError,match='Incomplete'): service.load_bundle(directory)
    manifest['artifacts']={f:'a'*64 for f in ['summary.json','selection.json','protocol.json','emission_predictions.csv','comparisons.csv']}
    for f in manifest['artifacts']: (directory/f).write_text('{}',encoding='utf-8')
    path.write_text(json.dumps(manifest),encoding='utf-8')
    with pytest.raises(ValueError,match='hash mismatch'): service.load_bundle(directory)


def test_ui_blocks_live_then_previews_and_invalidates_edited_inputs(source,monkeypatch):
    from streamlit.testing.v1 import AppTest
    from clicomap.dashboard import emission_forecast as ui
    b = bundle()
    b['summary']['source']['actual_period'] = '2016-01/2025-06'
    b['summary']['gates'] = [dict(production_approved=False)]
    b['summary']['comparisons'] = [dict(pollutant='NOx',role=role,rows=12,wape_pct=20.,bias_pct=1.)
        for role in ['selected_forecast','actual_generation_diagnostic','recent_generation_baseline','uniform_mass_baseline']]
    monkeypatch.setattr(ui,'load_bundle',lambda path:b)
    monkeypatch.setattr(ui,'load_inputs',lambda:(source,data.protocol(),{}))
    def app():
        from clicomap.dashboard.emission_forecast import render
        render()
    at = AppTest.from_function(app).run()
    assert not at.exception
    at.button(key='ef_calculate').click().run()
    assert at.error and not at.get('download_button')
    at.checkbox(key='ef_research').check()
    at.text_input(key='ef_issued').set_value('2023-12')
    at.text_input(key='ef_plan_date').set_value('2023-12-01')
    at.number_input(key='ef_generation').set_value(186000.)
    at.button(key='ef_calculate').click().run()
    assert not at.exception and not at.error
    assert len(at.get('download_button')) == 1
    assert at.session_state['ef_snapshot']['result']['rows'][0]['estimated_t'] == pytest.approx(186.)
    at.number_input(key='ef_generation').set_value(185000.).run()
    assert not at.get('download_button')
    at.button(key='ef_calculate').click().run()
    assert not at.exception and len(at.get('download_button')) == 1
    at.checkbox(key='ef_research').uncheck().run()
    at.button(key='ef_calculate').click().run()
    assert at.error and not at.get('download_button')

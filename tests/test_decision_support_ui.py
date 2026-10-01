"""Costs and current context survive the real planning/import/edit journey."""
from copy import deepcopy
from datetime import date, timedelta
from types import SimpleNamespace

import pandas as pd
import pytest
import streamlit as st

from planning_support import doc, data
from clicomap.dashboard import decision_support
from clicomap.planning.documents import dumps, document_for_save, parse_document


@pytest.fixture(autouse=True)
def no_real_context(monkeypatch):
    monkeypatch.setattr(decision_support, '_load_observed', lambda *args: (None, pd.DataFrame()))


def set_costs(app, plan, numbers):
    for field, value in zip(('investment', 'operating', 'savings', 'disruption'), numbers):
        app.number_input(key=f'pw_ds_cost_{plan}_{field}').set_value(value)
    app.run()
    assert not app.exception


def test_costs_copy_hide_switch_calculate_save_import_are_independent(app, monkeypatch):
    app.radio(key='pw_mode').set_value('long_term').run()
    app.checkbox(key='pw_ds_cost_enabled').check().run()
    set_costs(app, 'A', (100., 20., 30., 0.))
    app.button(key='pw_copy_b').click().run()
    assert doc(app, 'long_term')['draft']['decision_support']['economics']['plans']['B']['investment'] is None
    set_costs(app, 'B', (50., 10., 25., 5.))
    before = deepcopy(doc(app, 'long_term')['draft']['decision_support'])
    app.toggle(key='pw_b_enabled').set_value(False).run()
    app.toggle(key='pw_b_enabled').set_value(True).run()
    assert app.number_input(key='pw_ds_cost_B_investment').value == 50.
    app.radio(key='pw_mode').set_value('short_term').run()
    assert app.checkbox(key='pw_ds_cost_enabled').value
    code = doc(app, 'short_term')['draft']['region']
    app.number_input(key=f'pw_ds_pm25_{code}').set_value(45.).run()
    app.text_input(key=f'pw_ds_source_{code}').set_value('관측 지점 / 일평균').run()
    short = deepcopy(doc(app, 'short_term')['draft']['decision_support'])
    app.radio(key='pw_mode').set_value('long_term').run()
    assert doc(app, 'long_term')['draft']['decision_support'] == before
    app.button(key='pw_calculate').click().run()
    assert not app.exception
    original = document_for_save(doc(app, 'long_term'))
    reopened, _ = parse_document(dumps(original), data.load_geography().sgg_code.tolist(), [])
    assert reopened == original
    # A changed financial assumption also invalidates downloadable result snapshots.
    app.number_input(key='pw_ds_cost_A_investment').set_value(123.).run()
    assert next(e for e in app.get('download_button') if e.key == 'pw_report').disabled
    raw = dumps(original).encode()
    monkeypatch.setattr(st, 'file_uploader', lambda *a, **k: SimpleNamespace(getvalue=lambda: raw))
    app.run()
    app.button(key='pw_import').click().run()
    assert not app.exception
    assert app.number_input(key='pw_ds_cost_A_investment').value == 100.
    assert doc(app, 'short_term')['draft']['decision_support'] == short


@pytest.mark.parametrize('field', ['pw_start_date', 'pw_end_date'])
def test_clearing_evaluation_date_preserves_b_and_pending_policy_then_recovers(app, field):
    app.radio(key='pw_mode').set_value('short_term').run()
    original = app.date_input(key=field).value
    app.toggle(key='pw_b_enabled').set_value(True).run()
    app.slider(key='short_term_rp_reduction').set_value(30.).run()
    app.slider(key='short_term_rp_coverage').set_value(40.).run()
    app.text_input(key='short_term_rp_target_group').set_value('비상 제한 차량군').run()
    app.date_input(key=field).set_value(None).run()
    assert not app.exception and app.error
    assert app.button(key='pw_calculate').disabled
    assert app.toggle(key='pw_b_enabled').value
    assert app.slider(key='short_term_rp_reduction').value == 30.
    app.date_input(key=field).set_value(original).run()
    assert not app.exception
    assert app.slider(key='short_term_rp_coverage').value == 40.
    app.button(key='short_term_rp_submit').click().run()
    assert not app.button(key='pw_calculate').disabled


def test_short_default_starts_today_and_missing_baseline_is_not_invented(app):
    app.radio(key='pw_mode').set_value('short_term').run()
    draft = doc(app, 'short_term')['draft']
    expected = min(max(date.today(), date(2024, 1, 1)), date(2028, 12, 25))
    assert draft['start'] == expected.isoformat()
    assert draft['end'] == (expected + timedelta(days=6)).isoformat()
    assert 'baseline' not in draft.get('decision_support', {})
    code = draft['region']
    assert app.number_input(key=f'pw_ds_pm25_{code}').value is None
    app.date_input(key=f'pw_ds_date_{code}').set_value(None).run()
    assert not app.exception

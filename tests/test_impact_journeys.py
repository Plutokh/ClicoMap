"""Plan editing, evidence import, reopening and mode isolation."""
from types import SimpleNamespace

import streamlit as st

from planning_support import doc
from clicomap.planning.documents import dumps, parse_document, document_for_save
from clicomap.planning.impact_contract import empty_assessment


def test_research_import_calculate_reopen_clear_and_mode_isolation(app, monkeypatch, curve):
    app.checkbox(key='pw_impact_enabled').check().run()
    app.number_input(key='pw_rate_A').set_value(10.).run()
    app.button(key='pw_calculate').click().run()
    assert not app.exception
    assert doc(app)['calculation']['impact']['stages'][1]['status'] == 'missing'
    config = empty_assessment()
    config['population'] = dict(source='합성 인구 예시', spatial_assumption='지역 내 동일 농도',
        rows=[dict(region=r, period='representative_four_months', group='전체', age_min=0, age_max=130, population=1000.)
              for r in curve.bundle['receptor_ids']])
    original_uploader = st.file_uploader
    monkeypatch.setattr(st, 'file_uploader', lambda *a, **k: SimpleNamespace(getvalue=lambda: dumps(config).encode())
                        if k.get('key') == 'pw_impact_upload' else original_uploader(*a, **k))
    app.run()
    app.button(key='pw_impact_apply').click().run()
    assert not app.exception
    assert next(e for e in app.get('download_button') if e.key == 'pw_report').disabled
    app.button(key='pw_calculate').click().run()
    assert not app.exception
    result = doc(app)['calculation']['impact']
    assert result['exposure_totals'] and not result['health']
    saved = document_for_save(doc(app))
    assert parse_document(dumps(saved), [], curve.bundle['receptor_ids'])[0] == saved
    app.radio(key='pw_mode').set_value('long_term').run()
    assert not app.checkbox(key='pw_impact_enabled').value
    app.radio(key='pw_mode').set_value('research').run()
    assert app.checkbox(key='pw_impact_enabled').value
    assert doc(app)['draft']['assessment'] == config
    app.button(key='pw_impact_clear').click().run()
    assert doc(app)['draft']['assessment'] == empty_assessment()
    app.checkbox(key='pw_impact_enabled').uncheck().run()
    assert 'assessment' not in doc(app)['draft']
    app.button(key='pw_calculate').click().run()
    assert 'impact' not in doc(app)['calculation']


def test_invalid_import_preserves_previous_evidence(app, monkeypatch):
    app.checkbox(key='pw_impact_enabled').check().run()
    original_uploader = st.file_uploader
    monkeypatch.setattr(st, 'file_uploader', lambda *a, **k: SimpleNamespace(getvalue=lambda: b'{broken')
                        if k.get('key') == 'pw_impact_upload' else original_uploader(*a, **k))
    app.run()
    app.button(key='pw_impact_apply').click().run()
    assert not app.exception and app.error
    assert doc(app)['draft']['assessment'] == empty_assessment()

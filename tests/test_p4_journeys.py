"""Screen-level migration, export gating, and session isolation journeys."""
from copy import deepcopy
from dataclasses import asdict
import csv
import io
import json
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
import streamlit as st
from planning_support import doc, data
from clicomap.planning.documents import dumps, document_for_save, make_document, migration_source_bytes, parse_document
from clicomap.planning.drafts import new_draft
from clicomap.scenarios.regional import PolicyScenario
from clicomap.dashboard import planning_exports


@pytest.mark.parametrize('kind', ['long_term', 'short_term'])
def test_upload_migrate_calculate_save_reopen_and_preserve_other_mode(app, monkeypatch, kind):
    research = deepcopy(doc(app))
    code = data.load_geography().sgg_code.iloc[0]
    draft = new_draft('emissions', code)
    if kind == 'short_term':
        draft.update(period_mode='custom', start='2025-01-01', end='2025-01-07', year=2025)
    source = make_document(draft)
    source['schema_version'] = 4
    raw = (dumps(source) + '\r\n').encode('utf-8')
    monkeypatch.setattr(st, 'file_uploader', lambda *a, **k: SimpleNamespace(getvalue=lambda: raw))
    app.run()
    assert not app.exception
    assert app.radio(key='pw_import_action').value == 'compatibility'
    assert doc(app) == research  # selecting a file is not an import
    app.radio(key='pw_import_action').set_value(kind).run()
    app.button(key='pw_import').click().run()
    assert not app.exception
    assert app.radio(key='pw_mode').value == kind
    assert doc(app, kind)['calculation'] is None
    assert migration_source_bytes(doc(app, kind)) == raw
    assert doc(app) == research
    app.button(key='pw_calculate').click().run()
    assert doc(app, kind)['calculation'] is not None
    saved = dumps(document_for_save(doc(app, kind)))
    reopened, _ = parse_document(saved, data.load_geography().sgg_code.tolist(), ['11', '26', '44'])
    assert migration_source_bytes(reopened) == raw
    app.radio(key='pw_mode').set_value('research').run()
    app.radio(key='pw_mode').set_value(kind).run()
    assert migration_source_bytes(doc(app, kind)) == raw


def test_mixed_import_stays_compatible_and_invalid_file_keeps_plan(app, monkeypatch):
    code = data.load_geography().sgg_code.iloc[0]
    draft = new_draft('emissions', code)
    draft['plans']['A'] = [asdict(PolicyScenario('ev_transition', (code,), '2025-01-01', '2025-12-31', 20.))]
    draft['plans']['B'] = [asdict(PolicyScenario('industrial_control', (code,), '2025-01-01', '2025-01-07', 20., effect_mode='temporary'))]
    source = make_document(draft)
    source['schema_version'] = 4
    raw = dumps(source).encode()
    monkeypatch.setattr(st, 'file_uploader', lambda *a, **k: SimpleNamespace(getvalue=lambda: raw))
    app.run()
    assert len(app.radio(key='pw_import_action').options) == 1
    app.button(key='pw_import').click().run()
    assert app.radio(key='pw_mode').value == 'emissions'
    assert doc(app, 'emissions')['draft']['plans'] == json.loads(raw)['draft']['plans']
    before = deepcopy(doc(app, 'emissions'))
    raw = b'invalid json'
    app.run()
    assert app.error and not app.exception
    assert app.button(key='pw_import').disabled
    assert doc(app, 'emissions') == before


def test_csv_is_explicit_snapshot_bound_and_invalidated_on_edit(app, monkeypatch, tmp_path):
    monkeypatch.setenv('CLICOMAP_OUTPUT_ROOT', str(tmp_path / 'output'))
    actual = planning_exports.daily_download
    calls = []
    def counted(*args, **kwargs):
        calls.append(args[0]['input_hash'])
        return actual(*args, **kwargs)
    monkeypatch.setattr(planning_exports, 'daily_download', counted)
    app.radio(key='pw_mode').set_value('short_term').run()
    app.button(key='pw_calculate').click().run()
    assert not calls
    app.button(key='pw_prepare_daily').click().run()
    assert not app.exception and not app.error
    prepared = app.session_state['planning_daily_export']
    assert len(calls) == 1 and prepared['row_count'] == 21
    with ZipFile(io.BytesIO(prepared['data'])) as archive:
        rows = list(csv.DictReader(io.StringIO(archive.read('clicomap-daily.csv').decode('utf-8-sig'))))
        metadata = json.loads(archive.read('calculation.json'))
    assert len(rows) == 21 and metadata['input_hash'] == doc(app, 'short_term')['calculation']['input_hash']
    app.run()
    assert len(calls) == 1  # download rendering/rerun does not recalculate the ledger
    app.text_input(key='pw_name').set_value('changed input').run()
    assert app.button(key='pw_prepare_daily').disabled
    assert 'planning_daily_export' not in app.session_state
    assert len(calls) == 1


def test_data_change_during_download_discards_artifact(app, monkeypatch, tmp_path):
    monkeypatch.setenv('CLICOMAP_OUTPUT_ROOT', str(tmp_path / 'output'))
    app.radio(key='pw_mode').set_value('short_term').run()
    app.button(key='pw_calculate').click().run()
    def changed(*args, **kwargs):
        monkeypatch.setattr(data, 'input_revision', lambda: (('changed', None),))
        return {'data': b'not published', 'row_count': 0, 'input_hash': args[0]['input_hash']}
    monkeypatch.setattr(planning_exports, 'daily_download', changed)
    app.button(key='pw_prepare_daily').click().run()
    assert not app.exception
    assert any('자료가 변경' in error.value for error in app.error)
    assert 'planning_daily_export' not in app.session_state

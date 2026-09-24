"""Actual editor/copy/import/export flows keep evidence attached to its calculation."""
from copy import deepcopy
from datetime import datetime, timedelta
from io import BytesIO
import json
from types import SimpleNamespace
from zipfile import ZipFile

import pandas as pd
import pytest
import streamlit as st

from planning_support import data, doc
from clicomap.dashboard import current_air, official_forecast, decision_support
from clicomap.planning.documents import dumps, document_for_save, parse_document, fingerprint
from clicomap.reporting.project_report import report_html
from clicomap.reporting.detailed_report import detailed_report_html


@pytest.fixture
def live(app, monkeypatch):
    now = datetime.now(current_air.KST)
    stamp = (now - timedelta(minutes=30)).strftime('%Y-%m-%d %H:%M')
    issue = (now - timedelta(hours=1)).strftime('%Y-%m-%d %H시 발표')
    observations = [dict(pm25Value='35', dataTime=stamp, cityName='종로구', sidoName='서울')]
    bulletins = [dict(informCode='PM25', informData=now.date().isoformat(), dataTime=issue,
                     informGrade='서울 : 보통', informCause='대기 정체', informOverall='공식 발표 원문')]
    monkeypatch.setattr(decision_support, '_load_observed', lambda *a: (None, pd.DataFrame()))
    monkeypatch.setattr(current_air, 'get_api_key', lambda: 'private-test-key')
    monkeypatch.setattr(official_forecast, 'get_api_key', lambda: 'private-test-key')
    monkeypatch.setattr(current_air, '_fetch', lambda *a, **k: {'status': 'ok', 'items': observations})
    monkeypatch.setattr(official_forecast, '_fetch', lambda *a, **k: {'status': 'ok', 'items': bulletins})
    app.radio(key='pw_mode').set_value('short_term').run()
    return app, observations, bulletins


def test_multiple_policy_copy_edit_ab_save_reopen_offline_and_reports(live, monkeypatch, tmp_path):
    app, observations, bulletins = live
    monkeypatch.setenv('CLICOMAP_OUTPUT_ROOT', str(tmp_path / 'export'))
    app.slider(key='short_term_rp_reduction').set_value(50.).run()
    app.slider(key='short_term_rp_coverage').set_value(40.).run()
    app.slider(key='short_term_rp_compliance').set_value(80.).run()
    app.slider(key='short_term_rp_activity_reduction').set_value(100.).run()
    app.text_input(key='short_term_rp_target_group').set_value('승용차').run()
    app.button(key='short_term_rp_submit').click().run()
    app.selectbox(key='short_term_rp_kind').set_value('사업장 일시 가동제한').run()
    app.slider(key='short_term_rp_reduction').set_value(20.).run()
    app.slider(key='short_term_rp_coverage').set_value(100.).run()
    app.button(key='short_term_rp_submit').click().run()
    app.button(key='pw_copy_b').click().run()
    app.button(key='edit_regional_policies_b_0').click().run()
    app.slider(key='short_term_rp_reduction').set_value(70.).run()
    assert app.button(key='pw_calculate').disabled
    app.button(key='short_term_rp_submit').click().run()
    app.button(key='pw_calculate').click().run()
    saved = deepcopy(doc(app, 'short_term'))
    calc = saved['calculation']
    assert len(saved['draft']['plans']['A']) == len(saved['draft']['plans']['B']) == 2
    local = [r for r in calc['records'] if r['region'] == '11110']
    assert len(local) == 2 and local[0]['reduction_tonnes'] != local[1]['reduction_tonnes']
    assert calc['decision_evidence']['observation']['pm25'] == 35
    summary, detailed = report_html(calc, {}), detailed_report_html(calc, {})
    assert all('계산 당시 관측·공식 예보' in html and '보통' in html for html in (summary, detailed))
    app.button(key='pw_prepare_daily').click().run()
    with ZipFile(BytesIO(app.session_state['planning_daily_export']['data'])) as archive:
        metadata = json.loads(archive.read('calculation.json'))
    assert metadata['decision_evidence'] == calc['decision_evidence']
    observations[0]['pm25Value'] = '80'
    bulletins[0]['informGrade'] = '서울 : 나쁨'
    app.run()
    assert doc(app, 'short_term')['calculation'] == calc
    assert report_html(doc(app, 'short_term')['calculation'], {}) == summary
    serialized = dumps(document_for_save(saved))
    assert 'private-test-key' not in serialized
    reopened, _ = parse_document(serialized, data.load_geography().sgg_code.tolist(), [])
    assert dumps(reopened['calculation']) == dumps(calc)
    monkeypatch.setattr(current_air, '_fetch', lambda *a, **k: {'status': 'network', 'items': []})
    monkeypatch.setattr(official_forecast, '_fetch', lambda *a, **k: {'status': 'auth', 'items': []})
    monkeypatch.setattr(st, 'file_uploader', lambda *a, **k: SimpleNamespace(getvalue=lambda: serialized.encode('utf-8')))
    app.run()
    app.button(key='pw_import').click().run()
    assert dumps(doc(app, 'short_term')['calculation']) == dumps(calc)
    assert any(b.label == '이전 계산 기록 보고서 저장' for b in app.get('download_button'))
    app.radio(key='pw_mode').set_value('long_term').run()
    app.radio(key='pw_mode').set_value('short_term').run()
    assert dumps(doc(app, 'short_term')['calculation']) == dumps(calc)
    app.button(key='pw_calculate').click().run()
    failed = doc(app, 'short_term')['calculation']
    assert failed['decision_evidence']['observation']['status'] == 'network'
    assert failed['decision_evidence']['observation']['pm25'] is None
    assert failed['decision_evidence']['forecast']['status'] == 'auth'
    assert failed['records'] == calc['records']
    assert failed['decision_evidence_hash'] != calc['decision_evidence_hash']


def test_saved_evidence_integrity_and_old_document_compatibility(live):
    app, _, _ = live
    app.button(key='pw_calculate').click().run()
    original = deepcopy(doc(app, 'short_term'))
    codes = data.load_geography().sgg_code.tolist()
    altered = deepcopy(original)
    altered['calculation']['decision_evidence']['observation']['pm25'] = 500
    with pytest.raises(ValueError, match='판단 근거'):
        parse_document(dumps(altered), codes, [])
    evidence = altered['calculation']['decision_evidence']
    evidence['forecast']['coverage'][0]['available'] = False
    altered['calculation']['decision_evidence_hash'] = fingerprint(evidence)
    with pytest.raises(ValueError):
        parse_document(dumps(altered), codes, [])
    old = deepcopy(original)
    old['calculation'].pop('decision_evidence')
    old['calculation'].pop('decision_evidence_hash')
    assert parse_document(dumps(old), codes, [])[0] == old

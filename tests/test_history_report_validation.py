"""Formatting compatibility and semantic validation at public report boundaries."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

import pytest

from clicomap.planning.documents import dumps,fingerprint
from clicomap.reporting import question_history as report
from report_validation_support import synthetic_record,public_results


PUBLIC=('summary','review_answer','chart_svg','model_daily_rows','model_chart_svg','fragment',
        'html_report','csv_report','download_artifacts')


def _rehash(doc):
    doc['content_hash']=fingerprint({k:v for k,v in doc.items() if k!='content_hash'})
    return doc


def test_prechange_public_outputs_and_media_identity_remain_exact():
    expected=json.loads((Path(__file__).parent/'fixtures/history_report_38f6a1e.json').read_text('utf-8'))
    doc=synthetic_record();before=deepcopy(doc)
    assert doc['content_hash']==expected['synthetic_record_hash']
    values=public_results(report,doc)
    assert {name:sha256((value if isinstance(value,str) else dumps(value)).encode()).hexdigest()
            for name,value in values.items()}==expected['output_sha256']
    bundle=report.download_artifacts(doc)
    for item in bundle['files']:item['bytes']=len(item.pop('data'))
    assert bundle==expected['bundle'] and doc==before


def test_public_boundaries_validate_and_nested_formatting_stays_bounded(monkeypatch):
    original=report.checked;calls=[]
    def checked(doc):
        calls.append(doc['content_hash'])
        return original(doc)
    monkeypatch.setattr(report,'checked',checked)
    doc=synthetic_record()
    for name in PUBLIC:
        calls.clear();getattr(report,name)(doc)
        assert 1<=len(calls)<=(3 if name=='download_artifacts' else 1),name


def test_public_outputs_reject_rehashed_causal_promotion():
    doc=synthetic_record()
    next(i for i in doc['answer_scope']['items'] if i['target']=='health')['status']='available'
    _rehash(doc)
    for name in PUBLIC:
        with pytest.raises(ValueError,match='답변 범위'):
            getattr(report,name)(doc)


@pytest.fixture(scope='module')
def source_record():
    from ghcnh_reference_support import real_case
    return real_case('11680','2025-01-22')[2]


@pytest.mark.parametrize('fault',['raw_source','derived_mean','explicit_selection'])
def test_every_public_output_rejects_rehashed_source_semantics(source_record,fault):
    doc=deepcopy(source_record)
    if fault=='raw_source':
        group=next(iter(doc['ghcnh_reference_context']['source_rows'].values()))
        group[0]['variables']['temperature_c']['raw']='777.7'
    elif fault=='derived_mean':
        doc['ghcnh_reference_context']['daily'][0]['variables']['temperature_c']['value']=999.
    else:doc['request']['ghcnh_reference']='yes'
    _rehash(doc)
    for name in PUBLIC:
        with pytest.raises(ValueError,match='후속 지상'):
            getattr(report,name)(doc)


@pytest.mark.parametrize('name',['model_daily_rows','model_chart_svg'])
def test_public_window_selection_still_requires_a_valid_window(name):
    with pytest.raises(ValueError,match='관측 창'):
        getattr(report,name)(synthetic_record(),'not-a-window')

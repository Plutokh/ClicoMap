import hashlib
import json
import numpy as np
import pandas as pd
import pytest
from clicomap.data_access.v4_spring import ROOT,load_tables
from clicomap.data_access.v4_replay import validate


def test_frozen_spring_contract_and_same_day_calibration_exclusion():
    metrics,regions,bounds,receipt=load_tables()
    frame=validate(pd.read_parquet(ROOT/'predictions.parquet'))
    assert len(frame)==receipt['eligible_region_days']==15083
    assert receipt['requested_region_days']==15250
    assert frame.date.nunique()==61 and frame.sgg_code.nunique()==250
    assert frame.date.min()==pd.Timestamp('2026-03-01')
    assert frame.date.max()==pd.Timestamp('2026-04-30')
    assert frame.train_end.eq(pd.Timestamp('2024-12-31')).all()
    assert not receipt['point_models_retrained']
    for point in ['v4','revision']:
        selected=metrics.loc[metrics.group.eq('all')&metrics.model.eq(point)].iloc[0]
        assert selected.mae==pytest.approx((frame.pm25-frame[point]).abs().mean())
        observed_coverage=frame.pm25.between(frame[point+'_context_lower'],frame[point+'_context_upper']).mean()
        assert selected.coverage==pytest.approx(observed_coverage)
        assert frame[point+'_calibration_end'].lt(frame.date).all()
    assert (metrics.coverage<.9).all()  # expose the measured failure; no nominal-90% promotion
    assert bounds.loc[bounds.group.eq('all'),'high_95'].iloc[0]<0
    assert bounds.loc[bounds.group.eq('high_35'),'high_95'].iloc[0]>0
    assert set(regions.model)=={'v4','revision'}


def test_spring_io_amendment_precedes_first_target_parse_and_keeps_producer_bytes():
    protocol=json.loads((ROOT/'protocol.json').read_text(encoding='utf-8'))
    amendment=json.loads((ROOT/'pre_target_io_amendment.json').read_text(encoding='utf-8'))
    access=json.loads((ROOT/'first_target_access.json').read_text(encoding='utf-8'))
    assert pd.Timestamp(protocol['frozen_at'])<pd.Timestamp(amendment['at'])<pd.Timestamp(access['at'])
    assert not amendment['model_parameters_changed'] and not amendment['statistical_method_changed']
    archive=ROOT/amendment['original_code_archive']
    assert hashlib.sha256(archive.read_bytes()).hexdigest()==amendment['old_sha256']
    assert amendment['old_sha256'] in protocol['source_code_sha256'].values()


def test_spring_artifact_tampering_is_rejected(tmp_path):
    receipt=json.loads((ROOT/'evaluation.json').read_text(encoding='utf-8'))
    for name in [*receipt['outputs'],'evaluation.json']:(tmp_path/name).write_bytes((ROOT/name).read_bytes())
    (tmp_path/'metrics.csv').write_text('changed',encoding='utf-8')
    with pytest.raises(ValueError,match='원장'):load_tables(tmp_path)


def test_new_holdout_display_keeps_scope_and_measured_coverage_visible():
    from streamlit.testing.v1 import AppTest
    app=AppTest.from_string("from clicomap.dashboard.v4_revision import _render_new_holdout\n_render_new_holdout('41250')",default_timeout=90).run()
    assert not app.exception
    assert any('2026년 3~4월' in m.value for m in app.markdown)
    assert any('4.391' in m.value and '4.303' in m.value for m in app.markdown)
    assert any('90% 목표를 충족하지 못했습니다' in c.value for c in app.caption)
    assert len(app.dataframe)==2

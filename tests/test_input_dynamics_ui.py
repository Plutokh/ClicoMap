import hashlib
import json
import pytest
from clicomap.utils.file_revision import file_revision
from clicomap.dashboard import input_dynamics as ui


def test_review_checks_windows_keys_and_rejects_changed_sources_or_artifacts(tmp_path, monkeypatch):
    monkeypatch.setattr(ui,'REPOSITORY',tmp_path)
    monkeypatch.setattr(ui,'ROOT',tmp_path/'analysis')
    ui.ROOT.mkdir()
    source=tmp_path/'inputs'/'observed.parquet'; source.parent.mkdir(); source.write_bytes(b'reviewed observations')
    artifact=ui.ROOT/'associations.parquet'; artifact.write_bytes(b'reviewed associations')
    report=ui.ROOT/'evaluation.json'
    digest=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
    report.write_text(json.dumps(dict(sources_and_code_unchanged=True,
        source_code_sha256={'inputs\\observed.parquet':digest(source)},
        outputs={artifact.name:{'sha256':digest(artifact)}})),encoding='utf-8')
    def load():
        return ui._verified((file_revision(report),file_revision(source)),(file_revision(artifact),))
    assert load()['sources_and_code_unchanged']
    artifact.write_bytes(b'changed association content')
    with pytest.raises(ValueError,match='산출물'):
        load()
    artifact.write_bytes(b'reviewed associations')
    source.write_bytes(b'changed observations')
    with pytest.raises(ValueError,match='입력'):
        load()


def test_reviewed_regional_ui_shows_negative_prior_comparison_and_keeps_selectors():
    from streamlit.testing.v1 import AppTest
    from clicomap.data_access.paths import DataPaths
    if not (DataPaths.from_environment().processed/'pm25_sgg_daily.parquet').exists():
        pytest.skip('Original reviewed observations are local-only')
    app=AppTest.from_string("from clicomap.dashboard.input_dynamics import render\nrender('11110')").run(timeout=30)
    assert not app.exception
    assert any('이전 4.979' in item.value and '5.025' in item.value for item in app.info)
    assert app.selectbox(key='pw_dynamics_method').value=='calendar_adjusted'
    app.selectbox(key='pw_dynamics_x').set_value('temperature_2m_c').run()
    app.selectbox(key='pw_dynamics_y').set_value('dewpoint_temperature_2m_c').run()
    assert not app.exception
    assert app.selectbox(key='pw_dynamics_x').value=='temperature_2m_c'
    assert app.selectbox(key='pw_dynamics_y').value=='dewpoint_temperature_2m_c'
    assert any('이 표의 결과 대상은 PM2.5로 고정' in c.value for c in app.caption)
    assert any('위의 선택은 상관행렬에만 적용' in c.value for c in app.caption)
    assert app.selectbox(key='pw_dynamics_method').label == '상관행렬의 비교 기준'
    assert any('기온과 PM2.5의 다변량 연관' in item.value for item in app.markdown)
    scores = next(frame.value for frame in app.dataframe if '90% 구간 실제 포함률' in frame.value)
    assert scores['90% 구간 실제 포함률'].dropna().between(0, 100).all()
    assert scores['90% 구간 실제 포함률'].isna().any()  # Models without intervals stay missing.
    assert scores['90% 구간 실제 포함률'].max() > 1

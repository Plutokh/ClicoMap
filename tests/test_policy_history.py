from copy import deepcopy
import hashlib
import json
from pathlib import Path
import pandas as pd
import pytest

from clicomap.data_access.policy_history import load_catalog, events_for_region, event_window, quality_checked_observations
from clicomap.data_access.history_replay import prepare_history


def test_official_catalog_keeps_real_implementation_differences_and_scope():
    catalog=load_catalog()
    busan=events_for_region(catalog,'26380')
    assert [e['id'] for e in busan]==['airkorea_755']
    assert '미시행' in busan[0]['vehicle_note']
    assert len(events_for_region(catalog,'11110'))==3
    assert not events_for_region(catalog,'42110')
    root=Path(__file__).resolve().parents[1]
    manifest=json.loads((root/'data/policy_history/2026-10-08/source_manifest.json').read_text(encoding='utf-8'))
    for source in manifest['sources']:
        assert next(e['source_sha256'] for e in catalog['events'] if e['id']==source['id'])==source['sha256']


def test_local_downloaded_notices_match_registered_hashes():
    root=Path(__file__).resolve().parents[1]
    manifest=json.loads((root/'data/policy_history/2026-10-08/source_manifest.json').read_text(encoding='utf-8'))
    if not all((root/s['local_path']).is_file() for s in manifest['sources']):
        pytest.skip('공고 원본은 로컬 수집 자료이며 Git에 포함하지 않습니다.')
    for source in manifest['sources']:
        data=(root/source['local_path']).read_bytes()
        assert hashlib.sha256(data).hexdigest()==source['sha256']


def test_partial_before_after_means_are_unknown_and_missing_days_are_retained():
    daily=pd.DataFrame(dict(sgg_code=['11110']*6,date=pd.date_range('2023-01-04',periods=6),pm25=[10.,20.,30.,40.,50.,60.]))
    history=prepare_history(daily,pd.DataFrame(),'11110')
    before=history['daily'].copy(deep=True)
    result=event_window(history,load_catalog()['events'][0])
    assert len(result['window'])==15
    assert result['summary'][0]['pm25_mean']==20.
    assert result['summary'][2]['valid_days']==2
    assert result['summary'][2]['pm25_mean'] is None
    assert result['difference_after_minus_before'] is None
    assert result['interpretation']=='observed_change_not_causal_policy_effect'
    pd.testing.assert_frame_equal(history['daily'],before)


def test_quality_flags_exclude_synthetic_or_unqualified_values_without_mutation():
    original=pd.DataFrame(dict(pm25=[10.,20.,30.,40.],quality_flag=['observed','observed','insufficient_hours','observed'],
        is_real=[True,False,True,True],is_interpolated=[False,False,False,True]))
    result=quality_checked_observations(original)
    assert result.pm25.notna().tolist()==[True,False,False,False]
    assert original.pm25.tolist()==[10.,20.,30.,40.]
    with pytest.raises(ValueError,match='유효성'):
        quality_checked_observations(original.drop(columns='quality_flag'))


def test_past_evidence_keeps_same_region_context_across_result_and_closes(app, monkeypatch):
    from clicomap.dashboard import policy_history_pip
    from planning_support import doc, data
    received=[]
    def load(observation_revision,weather_revision,region):
        received.append(region)
        daily=pd.DataFrame(dict(sgg_code=[region]*15,date=pd.date_range('2022-12-31',periods=15),pm25=list(range(15))))
        return prepare_history(daily,pd.DataFrame(),region)
    monkeypatch.setattr(policy_history_pip,'_load',load)
    app.radio(key='pw_mode').set_value('short_term').run()
    region=doc(app,'short_term')['draft']['region']
    app.button(key='pw_history_replay_open').click().run()
    assert not app.exception
    assert app.session_state['_past_evidence_open'] and received[-1]==region
    assert app.selectbox(key=f'pw_history_event_{region}').value=='airkorea_755'
    assert any('정책 감축 효과로 해석할 수 없습니다' in item.value for item in app.caption)
    app.button(key='pw_calculate').click().run()
    assert not app.exception and app.session_state['_past_evidence_open']
    second=data.load_geography().sgg_code.iloc[1]
    app.selectbox(key='pw_region').set_value(second).run()
    assert received[-1]==doc(app,'short_term')['draft']['region']
    assert received[-1]!=region
    app.button(key='pw_past_evidence_close').click().run()
    assert not app.exception and not app.session_state['_past_evidence_open']
    assert not any(item.key=='pw_past_evidence_close' for item in app.button)

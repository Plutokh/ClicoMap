from copy import deepcopy
import io
import json
from pathlib import Path
import shutil

import numpy as np
import pandas as pd
import pytest

from clicomap.planning import forecast_decision as decision
from clicomap.planning.forecast_input_clock import DEFAULT
from clicomap.reporting.regional_forecast import build, exports, validate_result


def test_decisions_distinguish_underprediction_from_missed_events_and_false_alarms():
    frame=pd.DataFrame(dict(date=pd.date_range('2025-01-01',periods=4),observed=[40.,20.,40.,35.],previous=[20.,40.,40.,35.],
        predicted=[30.,40.,40.,35.],lower=[10.,10.,10.,20.],upper=[45.,50.,50.,35.],training_p80=35.))
    point=decision.score(frame,decision.DEFAULT)
    assert (point['tp'],point['fn'],point['fp'],point['tn'])==(1,1,1,1)
    assert point['onset_n']==1 and point['onset_misses']==1
    upper=decision.score(frame,dict(decision.DEFAULT,rule='upper'))
    assert upper['tp']==2 and upper['fn']==0 and upper['fp']==1
    inclusive=decision.score(frame,dict(decision.DEFAULT,operator='ge'))
    assert inclusive['events']==3 and inclusive['tp']==2
    p80=decision.score(frame,dict(decision.DEFAULT,event='P80',threshold=None))
    assert p80==point


def test_unknown_probability_keeps_a_pending_question_until_rule_is_explicit():
    value,stated,issue=decision.interpret('90% 확률이면 경보')
    assert issue and not stated and value['rule']=='point'
    value,stated,issue=decision.interpret('확률 대신 상한 기준으로',value)
    assert not issue and stated and value['rule']=='upper'
    _,stated,issue=decision.interpret('상한 말고',value)
    assert issue and not stated


def test_real_six_region_results_match_independent_originals_and_known_event_counts():
    from scripts.research.verify_regional_service import verify_result
    f=dict(subset='onset',threshold=35.,operator='gt',measure='underprediction',reference='timestral_pm',view='high')
    out=build('SIX_CASES','2026-01-01','2026-04-30','고농도 시작일 미탐',input_clock=dict(DEFAULT,horizon=1),focus=f,decision=decision.DEFAULT,display_intent='decision')
    assert out['document']['decision_selected']['onset_misses']==34
    assert out['document']['pairs']==720 and verify_result(out)['maximum_difference']<1e-8
    upper=build('SIX_CASES','2026-01-01','2026-04-30','상한 경보',input_clock=dict(DEFAULT,horizon=1),focus=f,decision=dict(decision.DEFAULT,rule='upper'),display_intent='decision')
    a=upper['document']['decision_selected'];assert (a['fn'],a['fp'],a['issued'],a['onset_misses'])==(9,225,284,9)
    assert verify_result(upper)['maximum_difference']<1e-8


def test_real_missing_observations_and_empty_event_subset_are_explicit():
    out=build('44825','2025-01-01','2025-12-31','전체 오차',input_clock=dict(DEFAULT,horizon=1))
    assert out['document']['pairs']==360 and out['document']['missing_pairs']==5
    f=dict(subset='absolute',threshold=1000.,operator='gt',measure='coverage',reference='timestral_pm',view='high')
    zero=build('31140','2025-01-01','2025-12-31','관측농도1000초과',input_clock=dict(DEFAULT,horizon=1),focus=f)
    assert zero['document']['reference_comparison']['selected']['n']==0 and zero['metrics'][1]['value'] is None
    assert zero['document']['decision_selected']['events']==0 and zero['document']['decision_selected']['recall'] is None


@pytest.mark.parametrize('region,start,end,focus,lead',[
    ('SEOUL25','2025-01-01','2025-12-31',None,1),
    ('31140','2026-01-01','2026-12-31',None,1),
    ('31140','2025-01-01','2025-12-31',dict(subset='all',threshold=None,operator=None,measure='error',reference='selected_weather',view='summary'),2),
])
def test_unknown_geography_period_and_unverified_weather_lag_never_substitute(region,start,end,focus,lead):
    with pytest.raises(ValueError):build(region,start,end,'오차',input_clock=dict(DEFAULT,horizon=lead),focus=focus)


def test_portable_package_does_not_require_research_work_or_model_weights(tmp_path):
    from clicomap.data_access import regional_forecast as source
    from clicomap.data_access.paths import DataPaths
    directory=tmp_path/'data/processed/regional_forecast';directory.mkdir(parents=True)
    original=Path(source.source_revision()[0])
    for name in source.FILES:shutil.copyfile(original/name,directory/name)
    a=source.load();b=source.load(DataPaths(tmp_path/'data',tmp_path/'output'))
    pd.testing.assert_frame_equal(a[0],b[0]);assert a[1:]==b[1:]


def test_current_source_bytes_are_checked_even_after_a_cached_load(monkeypatch):
    from clicomap.data_access import regional_forecast as source
    source.load();original=Path.read_bytes
    def altered(path):
        raw=original(path)
        if path.name=='paired-forecasts.parquet' and path.parent.parent.name=='regional_forecast_service':return bytes([raw[0]^1])+raw[1:]
        return raw
    monkeypatch.setattr(Path,'read_bytes',altered)
    with pytest.raises(ValueError,match='변경'):source.load()


def test_exports_replay_all_fields_and_reject_a_resealed_false_alert():
    from clicomap.planning.documents import fingerprint
    from clicomap.reporting.forecast_review import exports as common_exports
    out=build('26290','2026-03-01','2026-03-31','미탐',input_clock=DEFAULT,display_intent='decision')
    files=common_exports(out);assert json.loads(files['json'])==out
    rows=pd.read_csv(io.BytesIO(files['csv']));assert len(rows)==len(out['document']['daily']) and set(rows.horizon)=={1,2}
    assert validate_result(out)==out
    bad=deepcopy(out);bad['document']['decision_selected']['fn']=0;bad['seal']=fingerprint({k:v for k,v in bad.items() if k!='seal'})
    with pytest.raises(ValueError):common_exports(bad)


def test_unavailable_interval_remains_pending_after_region_change():
    from clicomap.assistant.conversation import respond
    from scripts.research.audit_question_flows import resources
    data=resources();s=respond(None,'울산 남구2025년 PM2.5 예측 오차는?',data,today='2026-11-05')
    s=respond(s,'95% 범위로 볼게',data,today='2026-11-05');assert not s['result'] and 'interval' in s['forecast_context']['review_issues']
    s=respond(s,'부산 남구로 바꿔줘',data,today='2026-11-05');assert not s['result'] and 'interval' in s['forecast_context']['review_issues']
    s=respond(s,'90% 기준으로 볼게요',data,today='2026-11-05');assert s['result']['document']['region']=='26290'


def test_lower_bound_decision_uses_the_requested_low_event_operator():
    frame=pd.DataFrame(dict(date=pd.date_range('2025-01-01',periods=2),observed=[5.,30.],previous=[30.,5.],
        predicted=[15.,25.],lower=[5.,10.],upper=[20.,40.],training_p80=20.))
    event=dict(decision.DEFAULT,operator='le',threshold=10.,rule='lower')
    a=decision.score(frame,event)
    assert (a['tp'],a['fn'],a['fp'],a['tn'])==(1,0,1,0)

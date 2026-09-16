import json
import zipfile

import numpy as np
import pandas as pd
import pytest

from clicomap.pipeline import season_validation as sv
from clicomap.pipeline import season_sources as ss


def test_seen_winter_cannot_become_independent_spring(tmp_path,monkeypatch):
    path=tmp_path/'source.zip'
    with zipfile.ZipFile(path,'w') as z:
        z.writestr('2026년 1월.xlsx',b'not an actual workbook: must never be opened')
        z.writestr('2026년 2월.xlsx',b'not an actual workbook: must never be opened')
    monkeypatch.setattr(sv,'OUT',tmp_path/'output')
    monkeypatch.setattr(sv,'fingerprint',lambda p:{'source_file':str(p),'sha256':'test-only'})
    result=sv.run(path)
    assert result['missing_months']==[3,4,5]
    assert not result['independent_test_executed'] and not result['new_target_values_read']
    assert not (sv.OUT/'first_target_access.json').exists()


def test_ambiguous_source_month_is_rejected(tmp_path):
    path=tmp_path/'source.zip'
    with zipfile.ZipFile(path,'w') as z:
        z.writestr('a/2026년 3월.xlsx',b'')
        z.writestr('b/2026년 3월.xlsx',b'')
    with pytest.raises(ValueError,match='duplicate month'):
        sv.inventory(path)


def test_new_forecast_request_is_bounded_to_warmup_and_spring():
    request=ss.request()
    assert request['date']==['2025-12-31/2026-05-30']
    assert request['type']==['forecast']
    assert request['leadtime_hour']==[str(h) for h in range(16,40)]


def test_new_season_features_cannot_use_same_day_or_previous_full_day_pm():
    codes=sv.boundaries().sgg_code
    daily=pd.MultiIndex.from_product([pd.date_range('2026-01-01','2026-05-31'),codes],names=['date','sgg_code']).to_frame(index=False)
    daily['pm25']=20.
    old=pd.MultiIndex.from_product([pd.date_range('2025-12-01','2025-12-31'),codes],names=['date','sgg_code']).to_frame(index=False)
    old['pm25']=10.
    state=daily[['sgg_code','date']].copy()
    for c in sv.sc.mr.STATE_COLS:
        state[c]=2.
    cams=daily[['sgg_code','date']].copy(); cams['cams_pm25_forecast']=15.
    first=sv.features(daily,state,cams,old)
    changed=daily.copy(); changed.loc[changed.date.ge('2026-04-01'),'pm25']=99999.
    second=sv.features(changed,state,cams,old)
    cols=[*sv.sc.mr.COLUMNS,'cams_pm25_forecast']
    pd.testing.assert_frame_equal(first.loc[first.date.le('2026-04-02'),cols],second.loc[second.date.le('2026-04-02'),cols])
    assert second.loc[second.date.eq('2026-04-03'),'pm_lag2'].eq(99999.).all()


def test_new_season_assessment_does_not_accept_low_monthly_coverage():
    def report(monthly):
        return {'intervals':{'95':{'overall':{'coverage':.95,'mean_width':20.,'mean_interval_score':30.},
            'high_pm':{'coverage':.8}}},'months':{'3':{'coverage':monthly},'4':{'coverage':.95},'5':{'coverage':.95}}}
    result=sv.assess({'static':report(.95),'aci90':report(.90)},'aci90')
    assert not result['passed'] and not result['checks']['each_month_coverage']

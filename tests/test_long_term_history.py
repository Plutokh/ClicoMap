import json
import pandas as pd
import pytest
from clicomap.data_access.long_term_history import load_bundle,cases_for_region,annual_context,ROOT


def test_reviewed_actuals_are_not_targets_and_scopes_are_explicit(tmp_path):
    data=load_bundle()
    rows=pd.DataFrame(data['records'])
    assert cases_for_region(data,'11110')[0]['id']=='seoul_ev'
    assert all('26110'[:2] not in c['region_prefixes'] for c in cases_for_region(data,'26110'))
    industry=rows.loc[rows.case_id.eq('national_industry')]
    assert industry.loc[industry.status.eq('actual'),'year'].tolist()==[2020,2021,2022]
    assert industry.loc[industry.year.eq(2023)&industry.field.eq('supported_facilities'),'status'].iloc[0]=='target'
    assert rows.loc[rows.field.eq('subsidies_current_mkrw'),'value'].iloc[0]==126839
    for name in ['manifest.json','reviewed.json']:(tmp_path/name).write_bytes((ROOT/name).read_bytes())
    altered=json.loads((tmp_path/'reviewed.json').read_text(encoding='utf-8'));altered['records'][0]['value']=0
    (tmp_path/'reviewed.json').write_text(json.dumps(altered),encoding='utf-8')
    with pytest.raises(ValueError,match='검토 기록'):load_bundle(tmp_path)


def test_annual_context_masks_bad_days_and_retains_gaps_and_local_grain():
    days=pd.date_range('2024-01-01','2024-12-31')
    observed=pd.DataFrame(dict(sgg_code='11110',date=days,pm25=20.,quality_flag='observed',is_real=True,is_interpolated=False))
    weather=pd.DataFrame(dict(sgg_code='11110',date=days,wind_speed_mean_ms=2.,temperature_2m_c=10.,pblh_m=400.,
        quality_flag='reanalysis',is_interpolated=False,valid_hours=24))
    observed.loc[:99,'is_interpolated']=True
    weather.loc[:91,'valid_hours']=0
    rows=annual_context(observed,weather,'11110',[2023,2024])
    assert rows.loc[rows.year.eq(2023),'value'].isna().all()
    assert rows.loc[rows.year.eq(2024)&rows.field.eq('pm25'),'value'].isna().all()
    assert rows.loc[rows.year.eq(2024)&rows.field.eq('wind_speed_mean_ms'),'value'].isna().all()
    assert set(rows.scope)=={'11110'}
    weather.loc[91,'valid_hours']=24
    rows=annual_context(observed,weather,'11110',[2024])
    assert rows.loc[rows.field.eq('wind_speed_mean_ms'),'value'].iloc[0]==2.


def test_long_and_short_history_route_to_distinct_evidence(app):
    app.radio(key='pw_mode').set_value('long_term').run()
    app.button(key='pw_history_replay_open').click().run()
    assert not app.exception
    assert app.selectbox(key='pw_long_history_case_11110')
    assert app.multiselect(key='pw_long_history_factors_seoul_ev')
    app.multiselect(key='pw_long_history_factors_seoul_ev').set_value(['wind_speed_mean_ms']).run()
    app.button(key='pw_past_evidence_close').click().run()
    assert not any(s.key=='pw_long_history_case_11110' for s in app.selectbox)
    app.button(key='pw_history_replay_open').click().run()
    assert app.multiselect(key='pw_long_history_factors_seoul_ev').value==['wind_speed_mean_ms']
    app.button(key='pw_past_evidence_close').click().run()
    app.radio(key='pw_mode').set_value('short_term').run()
    app.button(key='pw_history_replay_open').click().run()
    assert not app.exception
    assert '시행 전후' in [t.label for t in app.tabs]
    assert not any(s.key=='pw_long_history_case_11110' for s in app.selectbox)

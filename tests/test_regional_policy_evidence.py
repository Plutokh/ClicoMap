import json
import numpy as np
import pandas as pd
import pytest
from clicomap.data_access.long_term_history import cases_for_region,case_matches_region
from clicomap.data_access.regional_policy_evidence import load_combined_bundle,annual_actual_rows,load_analysis,emission_context
from clicomap.research_validation.regional_policy import paired_annual_change,fiscal_profile,fixed_weather_explanation


def test_exact_municipality_scope_and_cumulative_exclusion():
    bundle=load_combined_bundle()
    assert cases_for_region(bundle,'41250')[0]['id']=='dongducheon_ev'
    assert cases_for_region(bundle,'28260')[0]['id']=='incheon_seo_industry'
    ddc=next(c for c in bundle['cases'] if c['id']=='dongducheon_ev')
    assert not case_matches_region(ddc,'41630')
    rows=annual_actual_rows(bundle,'dongducheon_ev')
    assert [r['value'] for r in rows if r['field']=='ev_supported']==[143,190,122]
    assert all(r['year']<2025 for r in rows)
    assert not any(r['field'].startswith('cumulative') for r in annual_actual_rows(bundle,'incheon_seo_industry'))


def test_fiscal_components_keep_local_share_and_unknown_social_cost():
    bundle=load_combined_bundle();rows=[r for r in bundle['records'] if r['case_id']=='incheon_seo_industry']
    cost=fiscal_profile(rows,2024)
    assert cost['district_own_outlay_krw']==327500000
    assert cost['public_outlay_krw']==1473900000
    assert cost['reported_total_minus_components_krw']==200000
    assert cost['social_resource_cost_krw'] is None
    assert cost['unit_cost_krw'] is None
    assert not fiscal_profile(rows,2025)['fiscal_ready']
    assert fiscal_profile(rows,2025)['public_outlay_krw'] is None
    analysis=load_analysis()
    assert analysis['policy_effect_validated'] is False
    assert analysis['relation_windows']['correlation_observation_end']=='2025-12-31'
    assert analysis['relation_windows']['conditional_coefficient_fit_end']=='2023-12-31'


def test_annual_comparison_uses_same_days_for_decomposition():
    dates=pd.date_range('2023-01-01','2024-12-31')
    after=(dates.year==2024).astype(float)
    frame=pd.DataFrame(dict(date=dates,observed=20+6*after,
        same_calendar_mean_weather=10+after,weather_sum=3+2*after,unexplained_residual=7+3*after))
    frame.loc[1,'weather_sum']=np.nan
    terms=['observed','same_calendar_mean_weather','weather_sum','unexplained_residual']
    result=paired_annual_change(frame,2024,terms)
    assert result['paired_days']==364
    assert result['observed_change']==6
    assert result['observed_change']==sum(result[t+'_change'] for t in terms[1:])
    assert result['policy_effect_ug_m3'] is None
    frame.loc[:110,'observed']=np.nan
    assert paired_annual_change(frame,2024,terms)['observed_change'] is None
    with pytest.raises(ValueError):paired_annual_change(pd.concat([frame,frame.iloc[:1]]),2024,terms)


def test_fixed_weather_model_does_not_fit_evaluation_targets():
    dates=pd.date_range('2018-01-01','2023-12-31');phase=np.arange(len(dates))/30
    frame=pd.DataFrame(dict(date=dates,pm25=20+np.sin(phase),temperature_2m_c=10+np.cos(phase),
        wind_speed_mean_ms=2+np.sin(phase)/3,pblh_m=400+10*np.cos(phase),precipitation_mm=1+np.sin(phase)/3))
    receipt,base=fixed_weather_explanation(frame)
    altered=frame.copy();altered.loc[altered.date.dt.year>=2022,'pm25']+=100
    other,changed=fixed_weather_explanation(altered)
    assert receipt==other
    assert np.allclose(base.weather_sum,changed.weather_sum)
    assert np.allclose(base.same_calendar_mean_weather,changed.same_calendar_mean_weather)
    assert np.allclose(changed.unexplained_residual-base.unexplained_residual,100)


def test_capss_missing_year_not_zero_or_projection():
    data=pd.DataFrame(dict(sgg_code=['41250']*3,year=[2023]*3,sector=['道路','제조업 연소','생산공정'],
        nox_tpy=[1,2,3],pm25_tpy=[1,2,3],quality_flag='observed',is_interpolated=False))
    rows=emission_context(data,'41250',[2023,2024])
    assert rows.value.isna().all()  # incomplete sector coverage is not a zero total


def test_local_history_connects_region_scoped_case_and_inventory(monkeypatch):
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv('CLICOMAP_DATA_ROOT',str(Path(__file__).resolve().parents[1]/'clicomap/data'))
    app=AppTest.from_string("from clicomap.dashboard.long_term_history import render\nrender('41250',{'41250':'경기 동두천시'})",default_timeout=90).run()
    assert not app.exception
    assert app.selectbox(key='pw_long_history_case_41250').value=='dongducheon_ev'
    factors=app.multiselect(key='pw_long_history_factors_dongducheon_ev')
    assert '도로이동 NOx' in ' '.join(factors.options)
    assert '기상 조건·주변 지역 변화와 검증 범위' in [e.label for e in app.expander]

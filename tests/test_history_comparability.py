from copy import deepcopy
from datetime import date,timedelta
import json
import pytest
from clicomap.planning.history_comparability import diagnose,WEATHER
from clicomap.planning.documents import fingerprint,dumps


def record(days=15):
    windows=[];daily=[]
    for identity,year in [('requested',2025),('prior-2024',2024)]:
        first=date(year,1,15);windows.append(dict(id=identity,start=first.isoformat(),end=(first+timedelta(days=days-1)).isoformat(),expected_days=days))
        for n in range(days):
            day=first+timedelta(days=n)
            daily.append(dict(window=identity,date=day.isoformat(),pm25=10.,wind_speed_mean_ms=1.,pblh_m=100.,precipitation_mm=0.,temperature_2m_c=-2.,source='synthetic_pm_source',
                weather_provenance=dict(source='synthetic_weather_source',source_sha256='b'*64,quality_flag='reanalysis',aggregation='synthetic_area_mean',valid_hours=24,is_interpolated=False)))
    return dict(windows=windows,daily=daily,policy_case_comparison=dict(announcement=dict(date='2025-01-22'))) if days==15 else dict(windows=windows,daily=daily)


def test_calendar_mix_and_joint_support_are_not_a_confidence_score():
    doc=record();before=deepcopy(doc);r=diagnose(doc)
    assert doc==before
    periods={p['id']:p for p in r['periods']}
    assert periods['case-before']['calendar_weekday_counts']==[1,1,0,0,0,0,1]
    assert periods['case-after']['calendar_weekday_counts']==[0,0,0,1,1,1,0]
    assert periods['requested']['joint_pm_all_weather_days']==15
    assert r['comparisons'][-1]['calendar_weekday_mix_equal'] is False
    assert r['weather_adjusted'] is False and r['confidence_score'] is None and r['causal_policy_effect'] is None


def test_missing_pm_and_weather_use_independent_and_joint_support():
    doc=record();after=next(r for r in doc['daily'] if r['date']=='2025-01-24')
    after['pm25']=None;after['pblh_m']=None
    for row in doc['daily']:
        if '2025-01-23'<=row['date']<='2025-01-25':row['wind_speed_mean_ms']=2.
    r=diagnose(doc);p=next(p for p in r['periods'] if p['id']=='case-after');c=r['comparisons'][-1]
    assert p['pm_valid_days']==2 and p['joint_pm_all_weather_days']==2
    assert p['weather']['wind_speed_mean_ms']['valid_days']==3 and p['weather']['pblh_m']['valid_days']==2
    assert c['full_weather_difference_right_minus_left']['wind_speed_mean_ms']==1
    assert c['full_weather_difference_right_minus_left']['pblh_m'] is None
    assert c['full_weather_difference_right_minus_left']['precipitation_mm']==0
    assert p['pm_weekday_counts']==[0,0,0,1,0,1,0]


def test_all_missing_weather_is_not_zero_and_weekday_match_is_not_sufficiency():
    doc=record(7)
    for row in doc['daily']:
        for field in WEATHER:row[field]=None
    r=diagnose(doc)
    assert r['comparisons'][0]['calendar_weekday_mix_equal'] is True
    assert all(p['joint_pm_all_weather_days']==0 and not p['weather_source_records'] for p in r['periods'])
    assert all(v is None for v in r['comparisons'][0]['full_weather_difference_right_minus_left'].values())


def test_calendar_and_source_day_labels_remain_independent():
    doc=record();doc['traffic_context']=dict(daily=[dict(window='requested',date='2025-01-27',reported_day_labels=['일'])])
    doc['speed_context']=dict(daily=[dict(window='requested',date='2025-01-27',reported_day_label='월')])
    r=diagnose(doc);p=r['periods'][0]
    assert p['calendar_weekday_counts'][0]==2
    assert p['traffic_reported_day_labels']=={'일':1} and p['speed_reported_day_labels']=={'월':1}
    from clicomap.reporting.history_comparability import label_rows
    assert label_rows(r)[0]['교통량원문요일']=='일 1일'


@pytest.mark.parametrize('change',['duplicate','missing_day','bad_value','date_time','bad_window','wrong_days'])
def test_bad_calendar_and_measurements_rejected(change):
    doc=record()
    if change=='duplicate':doc['daily'].append(deepcopy(doc['daily'][0]))
    elif change=='missing_day':doc['daily'].pop(0)
    elif change=='bad_value':doc['daily'][0]['pm25']=float('nan')
    elif change=='date_time':doc['daily'][0]['date']='2025-01-15T00:00:00'
    elif change=='bad_window':doc['daily'][0]['window']='unknown'
    else:doc['windows'][0]['expected_days']=14
    with pytest.raises(ValueError):diagnose(doc)


def test_portable_history_extension_retains_old_values_and_rejects_rehashed_diagnostics():
    from planning_support import observations_only_history
    from clicomap.planning.question_history import assess,checked
    from clicomap.reporting.question_history import html_report,csv_report
    data,request=observations_only_history();old=assess(data,request)
    data['source']['comparability']=dict(version=2,code_sha256={})
    current=assess(data,request);checked(current)
    assert all(current[k]==old[k] for k in ('windows','availability','limitations'))
    assert [{k:v for k,v in row.items() if k!='weather_provenance'} for row in current['daily']]==old['daily']
    assert 'comparability_context' not in old and '비교 기간의 요일·PM·기상 자료 점검' not in html_report(old)
    assert html_report(current)==html_report(json.loads(dumps(current)))
    assert 'comparability_context' in csv_report(current)
    for key,value in [('weather_adjusted',True),('confidence_score',100),('causal_policy_effect',-1)]:
        bad=deepcopy(current);bad['comparability_context'][key]=value
        bad['content_hash']=fingerprint({k:v for k,v in bad.items() if k!='content_hash'})
        with pytest.raises(ValueError,match='동시 관측'):checked(bad)


def test_actual_case_weekday_mix_and_joint_support_source_revisions():
    from clicomap.data_access.question_history import load_history,revisions,COMPARABILITY_CODE
    from clicomap.planning.question_history import assess
    from clicomap.data_access.paths import REPOSITORY
    data=load_history('11680',event_id='airkorea_1026',speed_link_id='1220016200')
    q=dict(question='실제 공고 비교',region='11680',region_name='서울 강남구',start='2025-01-15',days=15,event_id='airkorea_1026',speed_link_id='1220016200')
    doc=assess(data,q);c=doc['comparability_context'];r=c['comparisons'][-1]
    assert r['calendar_weekday_mix_equal'] is False
    assert all(p['joint_pm_all_weather_days']==p['expected_days'] for p in c['periods'])
    weather=doc['policy_case_comparison']['weather_comparison']['after_minus_before_full_mean']
    assert r['full_weather_difference_right_minus_left']==pytest.approx(weather)
    day=next(row for row in doc['daily'] if row['date']=='2025-01-22')
    assert day['source']=='AirKorea final hourly'
    assert day['weather_provenance']['source']=='CDS/reanalysis-era5-single-levels'
    assert day['source_sha256']!=day['weather_provenance']['source_sha256']
    assert all(r['source']=='CDS/reanalysis-era5-single-levels' and r['quality_flag']=='reanalysis'
        for p in c['periods'] for r in p['weather_source_records'])
    assert all(str(REPOSITORY/name) in {v[0] for v in revisions()} for name in COMPARABILITY_CODE)


def test_history_comparability_widget_is_descriptive_and_downloadable(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from clicomap.dashboard import question_history as ui
    from planning_support import observations_only_history
    def load(*a):
        data,_=observations_only_history();data['source']['comparability']=dict(version=2,code_sha256={});return data
    monkeypatch.setattr(ui,'_load',load)
    app=AppTest.from_string('''import streamlit as st
from clicomap.dashboard.question_history import render
st.session_state['tested_history']=render('합성 관측 비교',{'fields':{'region':'11680','start':'2025-01-15','days':15}},
    [{'code':'11680','name':'서울 강남구'}],review=True)
''',default_timeout=40).run()
    app.button(key='qh_calculate').click().run()
    assert not app.exception
    assert any(e.label=='비교 기간의 요일·PM·기상 자료 점검' for e in app.expander)
    assert app.session_state['tested_history']['comparability_context']['confidence_score'] is None
    assert {'qh_html','qh_csv','qh_json'}<={b.key for b in app.get('download_button')}


def test_pm_source_is_never_used_as_weather_source_and_missing_metadata_stays_unknown():
    doc=record();context=diagnose(doc)
    assert context['version']==2
    assert context['periods'][0]['weather_source_records'][0]['source']=='synthetic_weather_source'
    assert 'synthetic_pm_source' not in json.dumps(context)
    for row in doc['daily']:row['weather_provenance']=None
    context=diagnose(doc)
    assert context['periods'][0]['weather_metadata_missing_days']==15
    assert context['periods'][0]['weather_source_records'][0]['source'] is None
    assert 'synthetic_pm_source' not in json.dumps(context)


def test_assess_keeps_weather_provenance_when_pm_is_missing():
    import pandas as pd
    from planning_support import observations_only_history
    from clicomap.planning.question_history import assess
    data,q=observations_only_history();q['days']=2
    data['source']['comparability']=dict(version=2,code_sha256={})
    data['observed'].loc[data['observed'].date.eq('2025-01-15'),'pm25']=None
    data['weather']=pd.DataFrame(dict(sgg_code=['11680']*2,date=pd.date_range('2025-01-15',periods=2),timezone=['Asia/Seoul']*2,
        quality_flag=['reanalysis']*2,is_interpolated=[False]*2,valid_hours=[24]*2,source=['synthetic_weather']*2,
        source_sha256=['b'*64]*2,aggregation=['synthetic_area_mean']*2,wind_speed_mean_ms=[1.]*2,pblh_m=[100.]*2,
        precipitation_mm=[0.]*2,temperature_2m_c=[-2.]*2))
    doc=assess(data,q);p=doc['comparability_context']['periods'][0]
    assert p['pm_valid_days']==1 and p['joint_pm_all_weather_days']==1
    assert p['weather_source_records'][0]['valid_days']==2 and p['weather_source_records'][0]['source']=='synthetic_weather'
    assert doc['daily'][0]['weather_provenance']['source']=='synthetic_weather'


@pytest.mark.parametrize('change',['missing_field','bad_quality','interpolated','partial_day'])
def test_qualified_weather_provenance_contract_rejected_when_inconsistent(change):
    doc=record();row=doc['daily'][0]
    if change=='missing_field':row.pop('weather_provenance')
    elif change=='bad_quality':row['weather_provenance']['quality_flag']='unreviewed'
    elif change=='interpolated':row['weather_provenance']['is_interpolated']=True
    else:row['weather_provenance']['valid_hours']=18
    with pytest.raises(ValueError):diagnose(doc)

from copy import deepcopy
from datetime import date
import csv,io,json
import numpy as np
import pandas as pd
import pytest
from clicomap.planning.question_history import assess,checked
from clicomap.reporting.question_history import summary,html_report,csv_report,chart_svg


def material(start='2022-01-01',end='2025-01-04'):
    dates=pd.date_range(start,end);n=len(dates)
    obs=pd.DataFrame(dict(sgg_code=['11680']*n,date=dates,pm25=[10.]*n,quality_flag=['observed']*n,
        is_real=[True]*n,is_interpolated=[False]*n,timezone=['Asia/Seoul']*n,
        source_sha256=['a'*64]*n,source=['AirKorea synthetic test']*n,station_count=[1]*n))
    return dict(observed=obs,weather=pd.DataFrame(),predictions=pd.DataFrame(),source={'model_status':'합성 관측만 사용'})


def request(start='2025-01-01',days=4):
    return dict(question='강남구에서 차량규제를 하면 과거 관측과 어떻게 비교할까?',region='11680',region_name='서울 강남구',start=start,days=days)


def models(dates,observed=10.,v4=8.,selected=11.):
    n=len(dates)
    return pd.DataFrame(dict(sgg_code=['11680']*n,date=pd.to_datetime(dates),pm25=[observed]*n,v4=[v4]*n,selected=[selected]*n,
        train_end=[pd.Timestamp('2021-12-31')]*n,v4_calibration_end=[pd.Timestamp('2021-12-31')]*n,
        revision_calibration_end=[pd.Timestamp('2021-12-31')]*n))


def test_requested_answers_are_frozen_without_changing_any_historical_numbers():
    plain=assess(material(),request());doc=assess(material(),request()|{'requested_targets':['health','observations','public_cost']})
    for key in ('windows','daily','availability','limitations'):assert plain[key]==doc[key]
    assert doc['request']['requested_targets']==['observations','public_cost','health']
    assert [row['status'] for row in doc['answer_scope']['items']]==['available','missing','missing']
    assert '요청한 결과와 현재 답변 범위' in html_report(doc)
    exported=list(csv.DictReader(io.StringIO(csv_report(doc).lstrip('\ufeff'))))
    assert json.loads(exported[0]['value_json'])==doc
    assert [json.loads(row['value_json']) for row in exported if row['section']=='answer_scope']==doc['answer_scope']['items']
    assert 'answer_scope' not in plain and '요청한 결과와 현재 답변 범위' not in html_report(plain)


def test_refingerprinting_cannot_promote_observations_to_causal_health_answers():
    from clicomap.planning.documents import fingerprint
    doc=assess(material(),request()|{'requested_targets':['health']})
    doc['answer_scope']['items'][0]['status']='available'
    doc['content_hash']=fingerprint({key:value for key,value in doc.items() if key!='content_hash'})
    with pytest.raises(ValueError,match='답변 범위'):checked(doc)


def test_full_windows_calendar_order_and_noncausal_difference():
    data=material();data['observed'].loc[data['observed'].date.dt.year.eq(2025),'pm25']=0.
    original=data['observed'].copy(deep=True);doc=assess(data,request())
    assert [w['start'] for w in doc['windows']]==['2025-01-01','2024-01-01','2023-01-01','2022-01-01']
    assert doc['windows'][0]['observed_full_mean']==0
    assert doc['windows'][1]['requested_minus_prior_full_mean']==-10
    assert len(doc['daily'])==16 and doc['policy_effect_validated'] is False
    pd.testing.assert_frame_equal(original,data['observed'])
    assert '政策' not in summary(doc) and '정책효과 검증' in summary(doc)
    assert '~' not in summary(doc)  # Multiple date separators must not become Markdown strikethrough.


@pytest.mark.parametrize('change',['missing_row','negative','nan','inf','interpolated','not_real','bad_quality'])
def test_invalid_and_absent_days_remain_gaps_not_zero_or_full_means(change):
    data=material();x=data['observed'];mask=x.date.eq('2025-01-02')
    if change=='missing_row':data['observed']=x.loc[~mask]
    elif change in ('negative','nan','inf'):x.loc[mask,'pm25']={'negative':-1.,'nan':np.nan,'inf':np.inf}[change]
    else:
        field,value={'interpolated':('is_interpolated',True),'not_real':('is_real',False),'bad_quality':('quality_flag','imputed')}[change]
        x.loc[mask,field]=value
    doc=assess(data,request());w=doc['windows'][0]
    assert w['valid_days']==3 and w['observed_partial_mean']==10 and w['observed_full_mean'] is None
    assert doc['daily'][1]['pm25'] is None
    assert all(w['requested_minus_prior_full_mean'] is None for w in doc['windows'])
    assert 'nan' not in json.dumps(doc,allow_nan=False).lower()


def test_future_reuses_latest_available_years_without_fake_prediction():
    doc=assess(material(),request('2030-01-01'))
    assert doc['windows'][0]['valid_days']==0 and doc['windows'][0]['observed_partial_mean'] is None
    assert [w['start'] for w in doc['windows'][1:]]==['2025-01-01','2024-01-01','2023-01-01']
    assert all(w['model_metrics']['model_v4']['n']==0 for w in doc['windows'])


def test_leap_start_not_changed_and_cross_year_duration_is_preserved():
    doc=assess(material('2018-01-01','2025-01-04'),request('2024-02-29',2))
    assert [w['start'] for w in doc['windows']]==['2024-02-29','2020-02-29']
    assert {w['year'] for w in doc['skipped_years']} >= {2023,2022,2021}
    doc=assess(material(),request('2024-12-31',3))
    assert doc['windows'][0]['end']=='2025-01-02' and len(doc['daily'])==9
    assert all(w['end']<'2024-12-31' for w in doc['windows'][1:])


def test_models_use_same_dates_and_current_observation_reference_and_error_sign():
    data=material();data['predictions']=models(['2025-01-01','2025-01-02','2025-01-03'])
    data['predictions'].loc[1,'pm25']=99.
    data['observed'].loc[data['observed'].date.eq('2025-01-03'),'is_interpolated']=True
    doc=assess(data,request());w=doc['windows'][0]
    assert w['model_metrics']['model_v4']==dict(n=1,mae=2.,rmse=2.,bias_observed_minus_model=2.)
    assert w['model_metrics']['model_selected']==dict(n=1,mae=1.,rmse=1.,bias_observed_minus_model=-1.)
    assert w['model_observation_mismatch_days']==1
    assert doc['daily'][1]['model_v4'] is None and doc['daily'][3]['model_selected'] is None


@pytest.mark.parametrize('fault',['duplicate','timezone','intraday','missing_hash','model_future','model_infinite'])
def test_ambiguous_dates_provenance_and_lookahead_rejected(fault):
    data=material()
    if fault=='duplicate':data['observed']=pd.concat([data['observed'],data['observed'].iloc[[0]]])
    if fault=='timezone':data['observed']['timezone']='UTC'
    if fault=='intraday':data['observed'].loc[0,'date']+=pd.Timedelta(hours=1)
    if fault=='missing_hash':data['observed'].loc[0,'source_sha256']=None
    if fault.startswith('model_'):
        data['predictions']=models(['2025-01-01'])
        data['predictions'].loc[0,'train_end' if fault=='model_future' else 'v4']=pd.Timestamp('2025-01-01') if fault=='model_future' else np.inf
    with pytest.raises(ValueError):assess(data,request())


def test_weather_requires_24_hour_noninterpolated_quality_and_does_not_fill():
    data=material();data['weather']=pd.DataFrame(dict(sgg_code=['11680']*2,date=pd.to_datetime(['2025-01-01','2025-01-02']),
        temperature_2m_c=[-3.,20.],wind_speed_mean_ms=[0.,1.],pblh_m=[100.,200.],precipitation_mm=[0.,5.],
        quality_flag=['reanalysis']*2,is_interpolated=[False]*2,valid_hours=[24,23],timezone=['Asia/Seoul']*2))
    doc=assess(data,request());w=doc['windows'][0]['weather']
    assert w['temperature_2m_c']==dict(valid_days=1,partial_mean=-3.)
    assert w['wind_speed_mean_ms']==dict(valid_days=1,partial_mean=0.)
    assert doc['daily'][1]['precipitation_mm'] is None


def test_portable_report_csv_snapshot_and_gap_chart_are_safe():
    data=material();data['observed'].loc[data['observed'].date.eq('2025-01-02'),'pm25']=np.nan
    doc=assess(data,request()|{'question':'<script>alert(1)</script>','region_name':'=unsafe <img onerror=alert(1)>'})
    html=html_report(doc);assert '<script>alert(1)</script>' not in html and '&lt;script&gt;' in html
    chart=chart_svg(doc);assert chart.count('<polyline')==5  # requested one isolated point + final pair, and 3 intact past windows
    rows=list(csv.DictReader(io.StringIO(csv_report(doc).lstrip('\ufeff'))))
    assert json.loads(rows[0]['value_json'])==doc and len([r for r in rows if r['section']=='daily'])==16
    data['source']['model_status']='changed';assert doc['source_snapshot']['model_status']!='changed'
    altered=deepcopy(doc);altered['daily'][0]['pm25']=999
    with pytest.raises(ValueError,match='변경'):checked(altered)


def test_optional_assistant_attachment_frozen_and_scope_mismatch_labelled():
    from assistant_support import spec,inputs
    from clicomap.assistant.engine import evaluate_request
    from clicomap.reporting.assistant_report import freeze_result,report_html,checked as checked_assistant
    history=assess(material(),request())
    record=freeze_result(evaluate_request(spec(),inputs()),{},historical_context=history)
    history['daily'][0]['pm25']=999
    assert record['historical_context']['daily'][0]['pm25']==10
    assert '지역 또는 기간이 다릅니다' in report_html(record)
    record['historical_context']['daily'][0]['pm25']=1000
    with pytest.raises(ValueError,match='변경'):checked_assistant(record)


def test_daily_model_timeline_uses_same_dates_and_breaks_missing_paths():
    from clicomap.reporting.question_history import model_chart_svg,model_daily_rows
    data=material('2025-01-01','2025-01-04');data['predictions']=models(pd.date_range('2025-01-01',periods=4))
    data['observed'].loc[1,'pm25']=np.nan
    doc=assess(data,request());before=deepcopy(doc)
    chart=model_chart_svg(doc);rows=model_daily_rows(doc)
    assert chart.count('<polyline')==6 and chart.count('<circle')==9
    assert rows[0]['날짜']=='2025-01-01' and rows[0]['관측빼기v4']=='2' and rows[0]['관측빼기선택']=='-1'
    assert rows[1]['관측']=='미산출' and rows[1]['기존v4']=='미산출'
    assert '2025-01-04' in chart and '기존 v4 (3/4일)' in chart
    assert doc==before


def test_single_day_zero_and_unavailable_model_are_visible_without_fabricated_values():
    from clicomap.reporting.question_history import model_chart_svg
    data=material('2025-01-01','2025-01-01');data['observed']['pm25']=0.
    doc=assess(data,request(days=1));chart=model_chart_svg(doc)
    assert chart.count('<circle')==1 and '0.0000µg/m³' in chart and '기존 v4 (0/1일)' in chart
    future=assess(data,request('2026-01-01',1));chart=model_chart_svg(future)
    assert '<circle' not in chart and '이 창의 유효 관측·모델 대조 자료 없음' in chart
    assert '관측 (0/1일)' in chart


def test_model_timeline_lookup_and_html_contains_all_windows_without_mutating_record():
    from clicomap.reporting.question_history import model_chart_svg,model_daily_rows
    doc=assess(material(),request());before=deepcopy(doc)
    with pytest.raises(ValueError,match='관측 창'):model_chart_svg(doc,'not-a-window')
    with pytest.raises(ValueError,match='관측 창'):model_daily_rows(doc,'not-a-window')
    html=html_report(doc)
    assert html.count('role="img"')==5  # one observed comparison plus four per-window model figures
    assert html.count('날짜별 농도·잔차 표')==4 and '2022-01-01부터 2022-01-04까지' in html
    assert doc==before


def case_material():
    data=material('2022-01-01','2025-01-10')
    event=dict(id='test-case',title='합성 휴일 공고',date='2025-01-02',start_hour=6,end_hour=21,sido_prefixes=['11'],
        vehicle_note='휴일 차량운행 제한·공공기관2부제 미시행',industry_note='합성 사업장 조정 공고. 실제 이행 강도 미확보.',
        scope_note='합성 서울 범위',source_url='https://example.test/notice',source_sha256='b'*64)
    data['selected_case']=event
    data['source']['policy_case_catalog']=dict(evidence_stage='official_announcement_not_verified_execution',coverage_note='합성 검수 목록이며 전체 이력 아님')
    data['observed'].loc[data['observed'].date.between('2025-01-03','2025-01-05'),'pm25']=6.
    data['predictions']=models(pd.date_range('2024-12-30',periods=7))
    data['predictions'].loc[data['predictions'].date.between('2025-01-03','2025-01-05'),'pm25']=6.
    return data,request('2024-12-26',15)|{'event_id':'test-case'}


def test_selected_case_three_complete_periods_observed_change_is_not_effect():
    data,r=case_material();doc=assess(data,r);case=doc['policy_case_comparison']
    assert [x['observed_full_mean'] for x in case['rows']]==[10.,10.,6.]
    assert case['after_minus_before_observed_mean']==-4.
    assert [x['model_paired_days'] for x in case['rows']]==[3,1,3]
    assert case['rows'][2]['residual_v4_full_mean']==-2.
    assert case['causal_policy_effect'] is None and case['actual_implementation_intensity'] is None
    assert doc['policy_effect_validated'] is False
    html=html_report(doc)
    assert '휴일 차량운행 제한·공공기관2부제 미시행' in html and '24시간 관측 일평균' in html
    assert '직후−직전 완비 관측 평균 차이' in html and '정책의 인과효과 아님' in html
    rows=list(csv.DictReader(io.StringIO(csv_report(doc).lstrip('\ufeff'))))
    assert json.loads(rows[0]['value_json'])==doc


def test_case_partial_before_is_missing_not_zero_and_zero_after_remains_valid():
    data,r=case_material();data['observed'].loc[data['observed'].date.eq('2024-12-31'),'is_interpolated']=True
    data['observed'].loc[data['observed'].date.between('2025-01-03','2025-01-05'),'pm25']=0.
    case=assess(data,r)['policy_case_comparison']
    assert case['rows'][0]['valid_days']==2 and case['rows'][0]['observed_full_mean'] is None
    assert case['rows'][2]['observed_full_mean']==0 and case['after_minus_before_observed_mean'] is None


@pytest.mark.parametrize('fault',['id','region','start','days','source','unselected'])
def test_case_scope_and_source_require_explicit_matching_selection(fault):
    data,r=case_material()
    if fault=='id':r['event_id']='other'
    if fault=='region':data['selected_case']['sido_prefixes']=['26']
    if fault=='start':r['start']='2024-12-27'
    if fault=='days':r['days']=14
    if fault=='source':data['source']['policy_case_catalog']=None
    if fault=='unselected':r.pop('event_id')
    with pytest.raises(ValueError):assess(data,r)


def test_short_review_answer_uses_frozen_facts_and_preserves_causal_boundary():
    from clicomap.reporting.question_history import review_answer
    data,r=case_material();doc=assess(data,r);before=deepcopy(doc)
    answer=review_answer(doc)
    assert '미시행' in answer and '-4.0000µg/m³' in answer and '직후3일과 직전3일' in answer
    assert '인과효과를 검증하지 않습니다' in answer
    assert answer in html_report(doc) and doc==before
    plain=assess(material(),request('2030-01-01'))
    assert '전기간 평균은 미산출' in review_answer(plain) and '사례를 연결하지 않았습니다' in review_answer(plain)


def case_weather_material():
    data,r=case_material();dates=pd.date_range('2024-12-30',periods=7);n=len(dates)
    data['weather']=pd.DataFrame(dict(sgg_code=['11680']*n,date=dates,timezone=['Asia/Seoul']*n,
        quality_flag=['reanalysis']*3+['asos_idw']*4,valid_hours=[24]*n,is_interpolated=[False]*n,
        wind_speed_mean_ms=[1.,2.,3.,4.,0.,0.,0.],pblh_m=[100.,200.,300.,400.,500.,600.,700.],
        precipitation_mm=[0.]*n,temperature_2m_c=[-4.,-3.,-2.,-1.,0.,1.,2.],source=['synthetic weather']*n,
        source_sha256=['c'*64]*n,aggregation=['polygon']*3+['station_idw']*4))
    return data,r


def test_case_weather_independent_calendar_pm_missing_and_mixed_evidence():
    from clicomap.reporting.question_history import case_weather_rows,review_answer
    data,r=case_weather_material();data['observed']=data['observed'].loc[data['observed'].date.ne('2024-12-31')]
    original=deepcopy(data);doc=assess(data,r);case=doc['policy_case_comparison'];weather=case['weather_comparison']
    assert case['after_minus_before_observed_mean'] is None
    assert weather['rows'][0]['variables']['wind_speed_mean_ms']['valid_days']==3
    assert weather['rows'][0]['variables']['wind_speed_mean_ms']['full_mean']==2.
    assert weather['after_minus_before_full_mean']['wind_speed_mean_ms']==-2.
    assert weather['after_minus_before_full_mean']['precipitation_mm']==0.
    assert weather['rows'][0]['variables']['temperature_2m_c']['full_mean']==-3.
    assert doc['windows'][0]['weather']['wind_speed_mean_ms']['valid_days']==7
    day=next(x for x in doc['daily'] if x['window']=='requested' and x['date']=='2024-12-31')
    assert day['pm25'] is None and day['wind_speed_mean_ms']==2. and day['model_v4'] is None
    source=weather['rows'][0]['variables']['wind_speed_mean_ms']['source_records'][0]
    assert source['quality_flag']=='reanalysis' and source['source_sha256']=='c'*64 and source['valid_days']==3
    table=case_weather_rows(doc)
    assert any(x['근거구성']=='ASOS 관측 기반 공간대용 3일' for x in table)
    assert '풍속(m/s) 2.00→0.00' in review_answer(doc) and '기상보정은 아닙니다' in review_answer(doc)
    pd.testing.assert_frame_equal(data['weather'],original['weather'])
    pd.testing.assert_frame_equal(data['observed'],original['observed'])
    assert '기상 행의 근거 메타데이터' in html_report(doc)
    rows=list(csv.DictReader(io.StringIO(csv_report(doc).lstrip('\ufeff'))))
    assert json.loads(rows[0]['value_json'])['policy_case_comparison']['weather_comparison']==weather


@pytest.mark.parametrize('fault',['hours','interpolated','quality','negative','missing_row','nan','inf'])
def test_case_weather_partial_days_do_not_become_full_differences(fault):
    data,r=case_weather_material();met=data['weather'];i=1
    if fault=='missing_row':data['weather']=met.drop(index=i)
    elif fault in ('negative','nan','inf'):met.loc[i,'wind_speed_mean_ms']={'negative':-1.,'nan':np.nan,'inf':np.inf}[fault]
    else:
        field,value={'hours':('valid_hours',23),'interpolated':('is_interpolated',True),'quality':('quality_flag','imputed')}[fault]
        met.loc[i,field]=value
    weather=assess(data,r)['policy_case_comparison']['weather_comparison'];before=weather['rows'][0]['variables']['wind_speed_mean_ms']
    assert before['valid_days']==2 and before['partial_mean']==2. and before['full_mean'] is None
    assert weather['after_minus_before_full_mean']['wind_speed_mean_ms'] is None
    assert weather['rows'][2]['variables']['wind_speed_mean_ms']['full_mean']==0.


def test_case_weather_missing_is_not_zero_and_legacy_record_does_not_gain_new_values():
    from clicomap.reporting.question_history import case_weather_rows,case_weather_fragment,review_answer
    from clicomap.planning.documents import fingerprint
    data,r=case_material();doc=assess(data,r);weather=doc['policy_case_comparison']['weather_comparison']
    assert all(value is None for value in weather['after_minus_before_full_mean'].values())
    assert all(row['근거구성']=='미확보' for row in case_weather_rows(doc))
    assert '보유 기상 배경은' not in review_answer(doc)
    legacy=deepcopy(doc);legacy['policy_case_comparison'].pop('weather_comparison')
    legacy['content_hash']=fingerprint({k:v for k,v in legacy.items() if k!='content_hash'})
    assert case_weather_rows(legacy)==[] and '새 값을 추정하지 않습니다' in case_weather_fragment(legacy)
    assert '풍속(m/s)' not in review_answer(legacy)


def test_announcement_day_zero_only_marks_explicit_case_requested_window():
    from clicomap.reporting.question_history import model_chart_svg,model_daily_rows
    data,r=case_material();doc=assess(data,r);original=deepcopy(doc)
    chart=model_chart_svg(doc);rows=model_daily_rows(doc)
    assert '공고일=0 · 2025-01-02' in chart and '-7일' in chart and '+7일' in chart
    assert 'M465.00,25V205' in chart and '실제 이행 확인 아님' in chart
    assert [row['공고일대비일'] for row in rows]==list(range(-7,8))
    assert rows[7]['날짜']=='2025-01-02' and rows[7]['공고일대비일']==0
    past=doc['windows'][1]['id']
    assert '공고일=0' not in model_chart_svg(doc,past)
    assert all('공고일대비일' not in row for row in model_daily_rows(doc,past))
    plain=assess(material(),request());assert '공고일=0' not in model_chart_svg(plain)
    assert doc==original


def context_material():
    from planning_support import synthetic_history_context
    data,r=case_material();context=synthetic_history_context(r['event_id'],r['region'],data['selected_case']['date'])
    data['policy_context']=context
    data['source']['policy_context']=dict(evidence_stage=context['evidence_stage'],**deepcopy(context['source_version']))
    return data,r


def narrative_material():
    from planning_support import synthetic_narrative_history_context
    data,r=case_material();context=synthetic_narrative_history_context(r['event_id'],r['region'],data['selected_case']['date'])
    data['policy_context']=context
    data['source']['policy_context']=dict(evidence_stage=context['evidence_stage'],**deepcopy(context['source_version']))
    return data,r


def test_narrative_freezes_report_and_plan_without_quantifying_or_changing_observations():
    from clicomap.reporting.question_history import context_narrative_rows,context_activity_rows,context_validation_rows,review_answer
    plain,r=case_material();baseline=assess(plain,r)
    data,r=narrative_material();doc=assess(data,r);before=deepcopy(doc)
    for key in ('windows','daily','availability'):assert doc[key]==baseline[key]
    for key,value in baseline['policy_case_comparison'].items():assert doc['policy_case_comparison'][key]==value
    assert [row['근거단계'] for row in context_narrative_rows(doc)]==['시의 현장점검 보고','다음날 시행 계획']
    assert context_activity_rows(doc)==context_validation_rows(doc)==[]
    report=html_report(doc)
    assert '첨부 내용 미검수' in report and '다음날 시행 계획' in report and '휴일로 미시행' in report
    assert '행합빼기발표' not in report and '다음날 계획으로 서술' in review_answer(doc)
    assert doc==before
    data['policy_context']['narrative_report']['activities'][0]['description']='changed'
    assert doc['policy_case_comparison']['policy_context']['narrative_report']['activities'][0]['description']!='changed'
    assert json.loads(list(csv.DictReader(io.StringIO(csv_report(doc).lstrip('\ufeff'))))[0]['value_json'])==doc


@pytest.mark.parametrize('fault',['province','plan_as_executed','inspection_on_event','extra_numeric','numeric_report','end_time','unreviewed_source','quant_available','prior_stage'])
def test_narrative_contract_rejects_scope_timing_and_quantification_errors(fault):
    data,r=narrative_material();context=data['policy_context']
    if fault=='province':context['application_sido_prefix']='26'
    if fault=='plan_as_executed':context['narrative_report']['activities'][1]['status']='reported_field_inspection'
    if fault=='inspection_on_event':context['narrative_report']['activities'][0]['date']=context['event_date']
    if fault=='extra_numeric':context['narrative_report']['activities'][0]['reduction_tonnes']=0
    if fault=='numeric_report':context['activity_report']={'rows':[]}
    if fault=='end_time':context['release']={'reported_end':'2025-01-02T21:00:00+09:00'}
    if fault=='unreviewed_source':context['narrative_report']['source_id']='unreviewed-attachment'
    if fault=='quant_available':context['validation']['numeric_activity_available']=True
    if fault=='prior_stage':context['prior_action']['evidence_stage']='planned'
    with pytest.raises(ValueError):assess(data,r)


def test_reported_context_warns_about_previous_day_but_keeps_observed_calculations():
    from clicomap.reporting.question_history import review_answer,context_activity_rows,context_validation_rows
    plain,r=case_material();original=assess(plain,r)
    data,r=context_material();doc=assess(data,r);before=deepcopy(doc)
    for key in ('windows','daily','availability'):assert doc[key]==original[key]
    assert doc['policy_case_comparison']['after_minus_before_observed_mean']==-4.
    assert doc['policy_case_comparison']['actual_implementation_intensity'] is None
    assert '정책이 없던 기간과의 비교가 아닙니다' in review_answer(doc)
    assert '시군구별 실측 이행강도를 검증한 자료는 아닙니다' in review_answer(doc)
    assert any(row['보고값']=='미확인(원문 –)' for row in context_activity_rows(doc))
    assert any(row['발표합']==622 and row['비결측행합']==624 for row in context_validation_rows(doc))
    assert '시도 수준' in html_report(doc) and '행합빼기발표' in html_report(doc)
    assert '2025-01-02 21:00(한국시간)' in html_report(doc)
    assert doc==before
    data['policy_context']['activity_report']['row']['values']['cleaning_km_reported']=0
    assert doc['policy_case_comparison']['policy_context']['activity_report']['row']['values']['cleaning_km_reported']==14449
    rows=list(csv.DictReader(io.StringIO(csv_report(doc).lstrip('\ufeff'))))
    assert json.loads(rows[0]['value_json'])==doc


@pytest.mark.parametrize('fault',['id','region','date','province','stage','receipt','receipt_version','prior_date','prior_scope','automatic','without_case'])
def test_context_requires_matching_case_region_date_and_source_receipt(fault):
    data,r=context_material();context=data['policy_context']
    if fault=='id':context['event_id']='other'
    if fault=='region':context['requested_region']='26350'
    if fault=='date':context['event_date']='2025-01-03'
    if fault=='province':context['activity_report']['row']['application_sido_prefix']='26'
    if fault=='stage':context['evidence_stage']='measured_causal_effect'
    if fault=='receipt':data['source']['policy_context']=None
    if fault=='receipt_version':data['source']['policy_context']['catalog_sha256']='e'*64
    if fault=='prior_date':context['prior_action']['date']='2024-12-31'
    if fault=='prior_scope':context['prior_action']['application_sido_prefixes']=['26']
    if fault=='automatic':context['automatic_numeric_policy_input']=True
    if fault=='without_case':r.pop('event_id');data.pop('selected_case')
    with pytest.raises(ValueError):assess(data,r)

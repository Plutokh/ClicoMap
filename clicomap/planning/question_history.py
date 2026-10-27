"""Calendar-preserving descriptive context; never estimates a causal policy effect."""
from copy import deepcopy
from datetime import date, timedelta
import math
import re
import numpy as np
import pandas as pd

from .documents import fingerprint
from .question_requirements import validate_targets,history_answer_scope

VERSION = 'question_history_v1'
APPLICATION = 'ClicoMap Historical Context'
KEYS = {'question','region','region_name','start','days'}
WEATHER = ('wind_speed_mean_ms','pblh_m','precipitation_mm','temperature_2m_c')
LIMITATIONS = [
    '시군구 도시대기 PM2.5의 과거 배경 검토입니다. 시설 배출구·실내·도로변 노출이나 다른 물질의 측정과 동일하지 않습니다.',
    '같은 시작 월일·동일 일수라도 요일·기상·활동량·배출원·외부유입·동시 정책이 다릅니다. 기상 평균은 보정·원인 기여도가 아닙니다.',
    '유효일 부분평균과 전기간 완비 평균을 구분합니다. 완비된 두 창 사이에서만 전기간 평균 차이를 계산하며 정책 인과효과로 해석하지 않습니다.',
    '원장이 있는 동일 날짜의 현재 관측과 원장 관측이 일치할 때만 기존 v4와 보완 선택모형의 오차를 같은 표본으로 계산합니다. 잔차의 부호는 관측−모델입니다.',
    '당일 확정 기상을 포함한 회고 재현입니다. 당시 발행한 예보·새로운 미래자료 검증·정책 개입 후 농도반응 검증이 아닙니다. 조회 창의 오차가 전체 지역·계절 성능을 보장하지 않습니다.',
    '미래 농도·배출감축·건강편익·투자수익을 이 관측 비교로 산출하지 않습니다. 측정소 구성과 주소 기준 매칭의 변화도 장기 비교에 영향을 줄 수 있습니다.',
]


def _number(value):
    return float(value) if pd.notna(value) and math.isfinite(value) else None


def _case_weather(met,periods):
    """Independent calendar summaries of qualified weather, never adjustment."""
    weather=met.set_index('date');rows=[]
    source_fields=['quality_flag','source','source_sha256','aggregation']
    for period in periods:
        dates=pd.date_range(period['start'],period['end']);part=weather.reindex(dates);variables={}
        for field in WEATHER:
            valid=part.loc[part[field].notna()];sources=valid.reindex(columns=source_fields).fillna('').astype(str)
            records=[]
            for key,count in sources.groupby(source_fields,dropna=False,sort=True).size().items():
                records.append(dict(zip(source_fields,[value or None for value in key]),valid_days=int(count)))
            mean=_number(valid[field].mean())
            variables[field]=dict(valid_days=len(valid),partial_mean=mean,full_mean=mean if len(valid)==len(dates) else None,
                source_records=records)
        rows.append(dict(period=period['period'],start=period['start'],end=period['end'],expected_days=len(dates),variables=variables))
    differences={}
    for field in WEATHER:
        before,after=[row['variables'][field]['full_mean'] for row in (rows[0],rows[2])]
        differences[field]=None if before is None or after is None else after-before
    return dict(method='unadjusted_calendar_period_summary',rows=rows,after_minus_before_full_mean=differences,
        provenance_note='근거 구성은 유효한 행의 메타데이터입니다. 파일 버전은 source_snapshot.weather에 보존하며, 행 해시는 새 원문 재검증을 뜻하지 않습니다.',
        limitations=[
            '재분석은 관측 또는 당시 발행 예보가 아닙니다. ASOS IDW는 관측 기반 공간 대용이며 시군구 현장 실측과 구분합니다.',
            '24시간·비보간·검토한 품질의 변수만 집계합니다. PM2.5의 결측과 독립적으로 기상 유효일을 셉니다.',
            '부분평균은 유효일만 사용합니다. 전후 차이는 양쪽3일이 모두 완비된 변수만 계산합니다. 강수 평균은 일강수량의 일평균이며 기간 누적강수와 다릅니다.',
            '같은 기간의 기상 배경 비교이며 기상보정·원인 기여율·정책 인과효과가 아닙니다. 외부유입·동시정책·실제 이행 자료가 더 필요합니다.'])


def _dates(frame,label):
    frame=frame.copy(deep=True)
    frame['sgg_code']=frame.sgg_code.astype(str).str.zfill(5)
    frame['date']=pd.to_datetime(frame.date,errors='coerce')
    if (frame.date.isna().any() or frame.duplicated(['sgg_code','date']).any()
        or frame.date.dt.tz is not None or not frame.date.eq(frame.date.dt.normalize()).all()):
        raise ValueError(label+'의 고유한 KST 달력 날짜를 확인하세요.')
    if 'timezone' in frame and not frame.timezone.eq('Asia/Seoul').all():
        raise ValueError(label+'의 한국시간 기준을 확인하세요.')
    return frame


def assess(data,request):
    if not isinstance(request,dict) or not KEYS<=set(request) or set(request)-KEYS-{'event_id','requested_targets','speed_link_id','bus_route_name','operator_id','ghcnh_reference'}:raise ValueError('관측 비교의 입력 항목을 확인하세요.')
    r=deepcopy(request)
    if 'ghcnh_reference' in r and (r['ghcnh_reference'] is not True or 'event_id' not in r):raise ValueError('후속 지상 참고는 실제 공고와 명시 선택이 필요합니다.')
    if 'requested_targets' in r:r['requested_targets']=validate_targets(r['requested_targets'])
    for key in ('question','region_name'):
        if not isinstance(r[key],str) or not 1<=len(r[key].strip())<=4000:raise ValueError('질문과 지역 이름을 확인하세요.')
    if not isinstance(r['region'],str) or not re.fullmatch(r'\d{5}',r['region']):raise ValueError('시군구를 선택하세요.')
    if 'speed_link_id' in r and (not isinstance(r['speed_link_id'],str) or not re.fullmatch(r'\d{10}',r['speed_link_id'])):
        raise ValueError('속도 링크 ID는10자리입니다.')
    if 'bus_route_name' in r and (not r['region'].startswith('11') or not isinstance(r['bus_route_name'],str) or not 1<=len(r['bus_route_name'])<=80):
        raise ValueError('서울 버스 노선명을 직접 선택하세요.')
    if 'operator_id' in r and (not r['region'].startswith('11') or not isinstance(r['operator_id'],str) or not re.fullmatch(r'[a-z0-9_-]{1,80}',r['operator_id'])):
        raise ValueError('회사 회계 참고자료를 직접 선택하세요.')
    if type(r['days']) is not int or not 1<=r['days']<=366:raise ValueError('비교 일수는1~366일입니다.')
    if not isinstance(r['start'],str):raise ValueError('비교 시작일을 확인하세요.')
    start=date.fromisoformat(r['start'])
    if start.isoformat()!=r['start'] or not 2000<=start.year<=2100:raise ValueError('비교 시작일을 확인하세요.')
    end=start+timedelta(days=r['days']-1)
    event=None
    if 'event_id' in r:
        event=deepcopy(data.get('selected_case'))
        if (not isinstance(r['event_id'],str) or not isinstance(event,dict) or event.get('id')!=r['event_id'] or
            r['region'][:2] not in event['sido_prefixes'] or r['days']!=15 or
            start!=date.fromisoformat(event['date'])-timedelta(days=7)):
            raise ValueError('검증 공고의 지역·id·전후15일 조회 조건이 일치해야 합니다.')
        case_source=data['source'].get('policy_case_catalog')
        if not isinstance(case_source,dict) or case_source.get('evidence_stage')!='official_announcement_not_verified_execution':
            raise ValueError('선택 공고의 원본 검증 기록을 확인하세요.')
    elif data.get('selected_case') is not None:raise ValueError('공고는 명시적으로 선택한 요청에서만 연결합니다.')
    context=deepcopy(data.get('policy_context'))
    if context is not None:
        narrative=context.get('context_kind')=='narrative' if isinstance(context,dict) else False
        stage=('official_narrative_implementation_and_plan_not_measured_effect' if narrative else
               'official_retrospective_activity_report_not_measured_effect')
        receipt=data['source'].get('policy_context',{})
        if (event is None or not isinstance(context,dict) or context.get('event_id')!=r.get('event_id') or
            context.get('event_date')!=event['date'] or context.get('requested_region')!=r['region'] or
            context.get('scope_level')!='sido_context_for_sgg_question' or context.get('evidence_stage')!=stage or
            not isinstance(receipt,dict) or receipt.get('evidence_stage')!=stage or context.get('automatic_numeric_policy_input') is not False or
            context.get('actual_implementation_intensity') is not None or context.get('causal_policy_effect') is not None):
            raise ValueError('검수한 집행 맥락의 사례·지역·시점·해석 범위가 일치해야 합니다.')
        if context.get('source_version')!={key:value for key,value in receipt.items() if key!='evidence_stage'}:
            raise ValueError('집행 맥락과 출처 검수 기록이 다릅니다.')
        if narrative:
            report=context.get('narrative_report');prior=context.get('prior_action')
            if (context.get('application_sido_prefix')!=r['region'][:2] or context.get('activity_report') is not None or
                context.get('release') is not None or not isinstance(report,dict) or not isinstance(prior,dict) or
                report.get('publication_date')!=prior.get('date') or prior.get('evidence_stage')!='government_reported_implementation' or
                report.get('vehicle_restriction_on_event_day')!='not_operated_holiday'):
                raise ValueError('서술형 맥락의 시도·게시일·미확보 정량보고·휴일 예외를 확인하세요.')
            activities=report.get('activities')
            if not isinstance(activities,list) or not activities:raise ValueError('서술형 시행보고와 계획이 필요합니다.')
            for activity in activities:
                if (not isinstance(activity,dict) or set(activity)!={'date','status','subject','location','description'} or
                    activity['status'] not in ('reported_field_inspection','planned') or
                    activity['date']!=(prior['date'] if activity['status']=='reported_field_inspection' else event['date']) or
                    any(not isinstance(activity[key],str) or not activity[key].strip() for key in ('subject','location','description'))):
                    raise ValueError('서술형 현장점검 보고와 다음날 계획의 날짜·항목을 확인하세요.')
            reviewed={source['id'] for source in context['source_version']['verified_sources'] if source.get('content_review_status')=='body_reviewed'}
            quality=context.get('validation',{})
            if (report.get('source_id') not in reviewed or prior.get('source_id') not in reviewed or
                quality.get('body_reviewed') is not True or quality.get('numeric_activity_available') is not False or
                quality.get('attachment_content_reviewed') is not False):
                raise ValueError('검수한 본문과 내용 미검수 첨부·정량자료 미확보를 구분하세요.')
        elif context['activity_report']['row']['application_sido_prefix']!=r['region'][:2]:
            raise ValueError('집행보고의 시도 범위가 질문 지역과 다릅니다.')
        prior=context.get('prior_action')
        if prior and (r['region'][:2] not in prior['application_sido_prefixes'] or
                      date.fromisoformat(prior['date'])!=date.fromisoformat(event['date'])-timedelta(days=1)):
            raise ValueError('전일 조치는 검수한 날짜·지역에만 연결합니다.')
    if 'timezone' not in data['observed']:raise ValueError('관측의 한국시간 기준을 확인하세요.')
    obs=_dates(data['observed'],'관측')
    obs=obs.loc[obs.sgg_code.eq(r['region'])].copy()
    if not {'quality_flag','is_real','is_interpolated','pm25'}<=set(obs):
        raise ValueError('관측의 유효성·보간 여부를 확인할 자료가 필요합니다.')
    qualified=obs.quality_flag.eq('observed')&obs.is_real.eq(True)&obs.is_interpolated.eq(False)
    obs.loc[~qualified,'pm25']=None
    obs['pm25']=pd.to_numeric(obs.pm25,errors='coerce').where(lambda x:np.isfinite(x)&x.ge(0))
    if 'source_sha256' not in obs or obs.loc[obs.pm25.notna(),'source_sha256'].isna().any():
        raise ValueError('유효 관측의 원본 출처 해시를 확인하세요.')
    if not obs.loc[obs.pm25.notna(),'source_sha256'].astype(str).str.fullmatch(r'[a-f0-9]{64}').all():
        raise ValueError('유효 관측의 원본 출처 해시를 확인하세요.')
    met=data['weather']
    if not met.empty:
        if 'timezone' not in met:raise ValueError('기상의 한국시간 기준을 확인하세요.')
        met=_dates(met,'기상')
        met=met.loc[met.sgg_code.eq(r['region'])].copy()
    else:met=pd.DataFrame(columns=['date',*WEATHER])
    required={'quality_flag','is_interpolated','valid_hours'}
    qualified=(met.quality_flag.isin(['reanalysis','asos_idw'])&met.is_interpolated.eq(False)&met.valid_hours.eq(24)) if required<=set(met) else pd.Series(False,index=met.index)
    for field in WEATHER:
        values=pd.to_numeric(met[field],errors='coerce').replace([np.inf,-np.inf],np.nan) if field in met else pd.Series(np.nan,index=met.index)
        if field!='temperature_2m_c':values=values.where(values.ge(0))
        met[field]=values.where(qualified)
    columns=['date','pm25',*[k for k in ('station_count','station_reference_used','source','source_sha256') if k in obs]]
    frame=obs[columns].merge(met[['date',*WEATHER]],on='date',how='outer',validate='one_to_one').sort_values('date').reset_index(drop=True)
    comparability=data['source'].get('comparability')
    weather_provenance={}
    if 'comparability' in data['source'] and (not isinstance(comparability,dict) or comparability.get('version')!=2):
        raise ValueError('기상 출처를 분리한 비교 점검2판으로 다시 조회하세요.')
    if comparability is not None:
        if comparability.get('version')!=2:raise ValueError('기상 출처를 분리한 비교 점검2판으로 다시 조회하세요.')
        for _,weather_row in met.iterrows():
            metadata={k:None if pd.isna(weather_row.get(k)) else str(weather_row[k]) for k in ('quality_flag','source','source_sha256','aggregation')}
            hours=pd.to_numeric(weather_row.get('valid_hours'),errors='coerce')
            metadata['valid_hours']=None if pd.isna(hours) else float(hours)
            interpolated=weather_row.get('is_interpolated')
            metadata['is_interpolated']=None if pd.isna(interpolated) else bool(interpolated)
            weather_provenance[weather_row['date']]=metadata
    for key in ('model_v4','model_selected'):frame[key]=np.nan
    frame['model_observation_mismatch']=False
    pred=data['predictions']
    if not pred.empty:
        pred=_dates(pred,'모델 원장');pred=pred.loc[pred.sgg_code.eq(r['region'])].copy()
        for field in ('train_end','v4_calibration_end','revision_calibration_end'):
            if not pd.to_datetime(pred[field]).lt(pred.date).all():raise ValueError('모델 학습·보정의 시간 분리를 확인하세요.')
        if not np.isfinite(pred[['v4','selected','pm25']]).all().all() or pred[['v4','selected','pm25']].lt(0).any().any():
            raise ValueError('모델 원장의 유효 농도를 확인하세요.')
        match=frame[['date','pm25']].merge(pred[['date','pm25','v4','selected']].rename(columns={'pm25':'reference'}),on='date',how='left',validate='one_to_one')
        agrees=np.isclose(match.pm25,match.reference,rtol=0,atol=1e-10,equal_nan=False)
        frame['model_observation_mismatch']=match.reference.notna()&match.pm25.notna()&~agrees
        frame['model_v4']=match.v4.where(agrees);frame['model_selected']=match.selected.where(agrees)
    valid=obs.loc[obs.pm25.notna()].sort_values('date')
    windows=[('requested',start)]
    skipped=[]
    for year in sorted(set(valid.date.dt.year.loc[valid.date.dt.year.lt(start.year)]),reverse=True):
        try:prior=start.replace(year=int(year))
        except ValueError:
            skipped.append(dict(year=int(year),reason='같은 시작 월일이 없는 연도. 윤일을 다른 날짜로 대체하지 않음.'));continue
        if prior+timedelta(days=r['days']-1)>=start:continue
        windows.append((f'prior-{year}',prior))
        if len(windows)==4:break
    summaries=[];rows=[]
    for window,first in windows:
        dates=pd.date_range(first,periods=r['days']);part=frame.set_index('date').reindex(dates)
        values=part.pm25.dropna();n=len(values)
        paired=part.loc[part[['pm25','model_v4','model_selected']].notna().all(axis=1)]
        metrics={}
        for key in ('model_v4','model_selected'):
            errors=paired.pm25-paired[key]
            metrics[key]=dict(n=len(errors),mae=_number(errors.abs().mean()),rmse=_number(np.sqrt((errors**2).mean())),bias_observed_minus_model=_number(errors.mean()))
        summaries.append(dict(id=window,start=first.isoformat(),end=dates[-1].date().isoformat(),expected_days=r['days'],valid_days=n,
            observed_partial_mean=_number(values.mean()),observed_full_mean=_number(values.mean()) if n==r['days'] else None,
            model_metrics=metrics,model_observation_mismatch_days=int(part.model_observation_mismatch.eq(True).sum()),
            weather={k:dict(valid_days=int(part[k].notna().sum()),partial_mean=_number(part[k].mean())) for k in WEATHER},
            station_counts=sorted({int(v) for v in part.get('station_count',pd.Series(dtype=float)).dropna()})))
        for i,(day,row) in enumerate(part.iterrows()):
            rows.append(dict(window=window,date=day.date().isoformat(),relative_day=i+1,
                pm25=_number(row.pm25),model_v4=_number(row.model_v4),model_selected=_number(row.model_selected),
                **{k:_number(row[k]) for k in WEATHER},station_count=_number(row.get('station_count')),
                station_reference_used=None if pd.isna(row.get('station_reference_used')) else bool(row.station_reference_used),
                model_observation_mismatch=bool(row.model_observation_mismatch==True),
                source=None if pd.isna(row.get('source')) else str(row.source),
                source_sha256=None if pd.isna(row.get('source_sha256')) else str(row.source_sha256)))
            if comparability is not None:rows[-1]['weather_provenance']=deepcopy(weather_provenance.get(day))
    target=summaries[0]['observed_full_mean']
    for part in summaries:
        previous=part['observed_full_mean']
        part['requested_minus_prior_full_mean']=target-previous if part['id']!='requested' and target is not None and previous is not None else None
    payload=dict(schema_version=1,application=APPLICATION,model_version=VERSION,request=r,
        availability=dict(first_valid=None if valid.empty else valid.date.min().date().isoformat(),last_valid=None if valid.empty else valid.date.max().date().isoformat(),valid_days=len(valid)),
        windows=summaries,daily=rows,skipped_years=skipped,source_snapshot=deepcopy(data['source']),
        policy_effect_validated=False,operational_forecast=False,limitations=deepcopy(LIMITATIONS))
    if event is not None:
        when=pd.Timestamp(event['date']);case_rows=[]
        for label,offset,count in [('직전3일',-3,3),('공고일',0,1),('직후3일',1,3)]:
            dates=pd.date_range(when+pd.Timedelta(days=offset),periods=count)
            part=frame.set_index('date').reindex(dates);values=part.pm25.dropna()
            paired=part.loc[part[['pm25','model_v4','model_selected']].notna().all(axis=1)]
            case_rows.append(dict(period=label,start=dates[0].date().isoformat(),end=dates[-1].date().isoformat(),
                expected_days=count,valid_days=len(values),observed_full_mean=_number(values.mean()) if len(values)==count else None,
                model_paired_days=len(paired),
                residual_v4_full_mean=_number((paired.pm25-paired.model_v4).mean()) if len(paired)==count else None,
                residual_selected_full_mean=_number((paired.pm25-paired.model_selected).mean()) if len(paired)==count else None))
        before,after=case_rows[0]['observed_full_mean'],case_rows[2]['observed_full_mean']
        payload['policy_case_comparison']=dict(announcement=event,rows=case_rows,
            after_minus_before_observed_mean=None if before is None or after is None else after-before,
            weather_comparison=_case_weather(met,case_rows),
            evidence_stage='official_announcement_not_verified_execution',actual_implementation_intensity=None,
            causal_policy_effect=None,limitations=[
                '공고의 수단·미시행 조건을 보존한 사례입니다. 시설별 실제 이행 강도·차량 준수율·주행량 감소는 미확보입니다.',
                '공고된 운영시간과24시간 도시대기 일평균의 측정 경계가 다릅니다. 전후 차이를 공고시간의 변화나 정책 감축량으로 쓰지 않습니다.',
                '고농도 상황에서 조치가 선정되고 기상·외부유입·동시정책이 함께 변합니다. 모델 잔차도 정책의 인과효과가 아닙니다.',
                '공고를 고르는 것은 과거 관측 조회에만 적용됩니다. 별도 차량·시설 시나리오의 조건·비용·건강 산출을 자동 설정하지 않습니다.'])
        if context is not None:payload['policy_case_comparison']['policy_context']=context
    if 'traffic_data' in data:
        from .traffic_history import compare as compare_traffic
        if data['traffic_data'].get('source_version')!=payload['source_snapshot'].get('traffic_history'):
            raise ValueError('교통 관측과 출처 스냅샷이 다릅니다.')
        payload['traffic_context']=compare_traffic(data['traffic_data'],summaries,r['region'],None if event is None else event['date'])
    if 'traffic_clock_data' in data or 'traffic_clock' in payload['source_snapshot']:
        from .traffic_clock import compare as compare_clock
        clock=data.get('traffic_clock_data')
        if (event is None or 'traffic_context' not in payload or not isinstance(clock,dict) or
            clock.get('source_version')!=payload['source_snapshot'].get('traffic_clock')):
            raise ValueError('공고 시간대의 원문·선택 공고·기준 고정 지점을 확인하세요.')
        payload['traffic_clock_context']=compare_clock(clock,payload['traffic_context'],summaries,event)
    if 'pm_clock_data' in data or 'pm_clock' in payload['source_snapshot']:
        from .pm_clock import compare as compare_pm_clock
        pm=data.get('pm_clock_data')
        if (event is None or not isinstance(pm,dict) or pm.get('region')!=r['region'] or
            pm.get('source_version')!=payload['source_snapshot'].get('pm_clock')):
            raise ValueError('PM 시간 원문·질문 지역·선택 공고·출처 스냅샷을 확인하세요.')
        payload['pm_clock_context']=compare_pm_clock(pm,summaries,event,payload['daily'],payload['source_snapshot']['observations'],payload.get('traffic_clock_context'))
    if 'weather_clock_data' in data or 'weather_clock' in payload['source_snapshot']:
        from .weather_clock import compare as compare_weather_clock
        clock=data.get('weather_clock_data')
        if (event is None or not isinstance(clock,dict) or clock.get('region')!=r['region'] or
            clock.get('source_version')!=payload['source_snapshot'].get('weather_clock')):
            raise ValueError('기상 시간 원장·질문 지역·선택 공고·출처 스냅샷을 확인하세요.')
        payload['weather_clock_context']=compare_weather_clock(clock,summaries,event,payload['daily'],payload['source_snapshot'].get('weather'),payload.get('pm_clock_context'))
    if 'surface_reference_data' in data or 'surface_reference' in payload['source_snapshot']:
        from .surface_reference import compare as compare_surface
        material=data.get('surface_reference_data')
        if (event is None or not isinstance(material,dict) or material.get('region')!=r['region'] or
            material.get('source_version')!=payload['source_snapshot'].get('surface_reference')):
            raise ValueError('지상 참고의 지역·공고·출처를 확인하세요.')
        payload['surface_reference_context']=compare_surface(material,summaries,event,payload.get('weather_clock_context'))
    if r.get('ghcnh_reference') and not isinstance(payload['source_snapshot'].get('ghcnh_reference_status'),str):
        raise ValueError('선택한 후속 지상 참고의 확보 상태가 없습니다.')
    if 'ghcnh_reference_data' in data or 'ghcnh_reference' in payload['source_snapshot']:
        from .ghcnh_reference import compare as compare_ghcnh
        material=data.get('ghcnh_reference_data')
        if (r.get('ghcnh_reference') is not True or event is None or not isinstance(material,dict) or material.get('region')!=r['region'] or
            material.get('source_version')!=payload['source_snapshot'].get('ghcnh_reference')):
            raise ValueError('후속 지상 참고의 선택·지역·공고·출처를 확인하세요.')
        payload['ghcnh_reference_context']=compare_ghcnh(material,summaries,event,payload.get('weather_clock_context'),payload.get('surface_reference_context'))
    if 'speed_data' in data:
        from .traffic_speed import compare as compare_speed
        if ('speed_link_id' not in r or data['speed_data'].get('source_version')!=payload['source_snapshot'].get('traffic_speed')):
            raise ValueError('선택한 속도 링크와 출처 스냅샷이 다릅니다.')
        payload['speed_context']=compare_speed(data['speed_data'],summaries,r['region'],r['speed_link_id'],None if event is None else event['date'])
    if 'bus_route_name' in r:
        from .bus_operations import compare as compare_bus
        bus=data.get('bus_operations_data')
        if not isinstance(bus,dict) or bus.get('source_version')!=payload['source_snapshot'].get('bus_operations'):
            raise ValueError('선택 버스의 원문·출처를 확인하세요.')
        payload['bus_operations_context']=compare_bus(bus,summaries,r['region'],r['bus_route_name'],None if event is None else event['date'])
    elif 'bus_operations_data' in data or 'bus_operations' in payload['source_snapshot']:
        raise ValueError('노선을 선택하지 않은 질문에 버스 자료를 연결할 수 없습니다.')
    if 'operator_id' in r:
        from .operator_finance import compare as compare_finance
        finance=data.get('operator_finance_data')
        if not isinstance(finance,dict) or finance.get('source_version')!=payload['source_snapshot'].get('operator_finance'):
            raise ValueError('선택 회사 회계자료와 원문 출처를 확인하세요.')
        payload['operator_finance_context']=compare_finance(finance,r,r['operator_id'])
    elif 'operator_finance_data' in data or 'operator_finance' in payload['source_snapshot']:
        raise ValueError('회사를 선택하지 않은 질문에 회계자료를 연결할 수 없습니다.')
    if 'comparability' in data['source']:
        from .history_comparability import diagnose
        if data['source']['comparability'].get('version')!=2:raise ValueError('비교 점검 버전을 확인하세요.')
        payload['comparability_context']=diagnose(payload)
    if 'requested_targets' in r:payload['answer_scope']=history_answer_scope(payload,r['requested_targets'])
    return dict(payload,content_hash=fingerprint(payload))


def checked(doc):
    if (doc.get('schema_version')!=1 or doc.get('application')!=APPLICATION or
        fingerprint({k:v for k,v in doc.items() if k!='content_hash'})!=doc.get('content_hash')):
        raise ValueError('관측 비교 기록이 변경되었습니다. 다시 조회하세요.')
    if 'ghcnh_reference' in doc['request'] and (doc['request']['ghcnh_reference'] is not True or 'event_id' not in doc['request'] or
        not isinstance(doc['source_snapshot'].get('ghcnh_reference_status'),str)):
        raise ValueError('후속 지상 참고의 명시 선택·공고·확보 상태를 확인하세요.')
    if 'operator_id' in doc['request'] or 'operator_finance_context' in doc or 'operator_finance' in doc['source_snapshot']:
        from .operator_finance import checked_context as check_finance
        context=doc.get('operator_finance_context')
        if not isinstance(context,dict) or context.get('source_version')!=doc['source_snapshot'].get('operator_finance'):
            raise ValueError('회사 회계 비교의 출처·선택 기록을 확인하세요.')
        check_finance(context,doc['request'],doc['request'].get('operator_id'))
    if ('bus_route_name' in doc['request'] or 'bus_operations_context' in doc or 'bus_operations' in doc['source_snapshot']):
        from .bus_operations import checked_context
        context=doc.get('bus_operations_context')
        if (not isinstance(context,dict) or context.get('source_version')!=doc['source_snapshot'].get('bus_operations')):
            raise ValueError('버스 정산 비교의 출처·노선 기록을 확인하세요.')
        checked_context(context,doc['windows'],doc['request']['region'],doc['request'].get('bus_route_name'),
                        doc.get('policy_case_comparison',{}).get('announcement',{}).get('date'))
    if 'traffic_context' in doc:
        from .traffic_history import compare as compare_traffic
        context=doc['traffic_context'];event=doc.get('policy_case_comparison',{}).get('announcement',{}).get('date')
        material=dict(version=1,region=doc['request']['region'],rows=context['source_rows'],source_version=context['source_version'])
        if (context['source_version']!=doc['source_snapshot'].get('traffic_history') or
            context!=compare_traffic(material,doc['windows'],doc['request']['region'],event)):
            raise ValueError('교통 비교의 고정 지점·완결성·해석 범위가 다릅니다.')
    if 'traffic_clock_context' in doc or 'traffic_clock' in doc['source_snapshot']:
        from .traffic_clock import checked_context as check_clock
        context=doc.get('traffic_clock_context');parent=doc.get('traffic_context')
        if (not isinstance(context,dict) or not isinstance(parent,dict) or
            context.get('source_version')!=doc['source_snapshot'].get('traffic_clock')):
            raise ValueError('공고 시간대 관측의 원문·고정 지점·선택 기록을 확인하세요.')
        check_clock(context,parent,doc['windows'],doc.get('policy_case_comparison',{}).get('announcement'))
    if 'pm_clock_context' in doc or 'pm_clock' in doc['source_snapshot']:
        from .pm_clock import checked_context as check_pm_clock
        context=doc.get('pm_clock_context')
        if (not isinstance(context,dict) or context.get('region')!=doc['request']['region'] or
            context.get('source_version')!=doc['source_snapshot'].get('pm_clock')):
            raise ValueError('PM 시간 비교의 지역·원문·선택 기록을 확인하세요.')
        check_pm_clock(context,doc['windows'],doc.get('policy_case_comparison',{}).get('announcement'),doc['daily'],doc['source_snapshot']['observations'],doc.get('traffic_clock_context'))
    if 'weather_clock_context' in doc or 'weather_clock' in doc['source_snapshot']:
        from .weather_clock import checked_context as check_weather_clock
        context=doc.get('weather_clock_context')
        if (not isinstance(context,dict) or context.get('region')!=doc['request']['region'] or
            context.get('source_version')!=doc['source_snapshot'].get('weather_clock')):
            raise ValueError('기상 시간 비교의 지역·원문·선택 기록을 확인하세요.')
        check_weather_clock(context,doc['windows'],doc.get('policy_case_comparison',{}).get('announcement'),doc['daily'],doc['source_snapshot'].get('weather'),doc.get('pm_clock_context'))
    if 'surface_reference_context' in doc or 'surface_reference' in doc['source_snapshot']:
        from .surface_reference import checked_context as check_surface
        check_surface(doc.get('surface_reference_context'),doc['windows'],doc.get('policy_case_comparison',{}).get('announcement'),
                      doc['request']['region'],doc['source_snapshot'].get('surface_reference'),doc.get('weather_clock_context'))
    if 'ghcnh_reference_context' in doc or 'ghcnh_reference' in doc['source_snapshot']:
        from .ghcnh_reference import checked_context as check_ghcnh
        if doc['request'].get('ghcnh_reference') is not True:raise ValueError('후속 지상 참고를 선택한 기록이 아닙니다.')
        check_ghcnh(doc.get('ghcnh_reference_context'),doc['windows'],doc.get('policy_case_comparison',{}).get('announcement'),
            doc['request']['region'],doc['source_snapshot'].get('ghcnh_reference'),doc.get('weather_clock_context'),doc.get('surface_reference_context'))
    if 'requested_targets' in doc['request'] or 'answer_scope' in doc:
        if doc.get('answer_scope')!=history_answer_scope(doc,doc['request'].get('requested_targets')):
            raise ValueError('관측 답변 범위와 실제 기록이 다릅니다.')
    if 'speed_context' in doc:
        from .traffic_speed import compare as compare_speed
        context=doc['speed_context'];event=doc.get('policy_case_comparison',{}).get('announcement',{}).get('date')
        material=dict(version=1,region=doc['request']['region'],link_id=doc['request'].get('speed_link_id'),
            rows=context['source_rows'],source_version=context['source_version'])
        if (context['source_version']!=doc['source_snapshot'].get('traffic_speed') or
            context!=compare_speed(material,doc['windows'],doc['request']['region'],material['link_id'],event)):
            raise ValueError('속도 비교의 원문·완결성·해석 범위가 다릅니다.')
    if 'comparability' in doc['source_snapshot'] or 'comparability_context' in doc:
        from .history_comparability import diagnose
        marker=doc['source_snapshot'].get('comparability')
        if not isinstance(marker,dict) or marker.get('version')!=2 or doc.get('comparability_context')!=diagnose(doc):
            raise ValueError('요일·기상 동시 관측 점검과 원장이 다릅니다.')
    return doc

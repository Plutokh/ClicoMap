"""Same fixed detectors and announcement clock bounds; descriptive observations only."""
from copy import deepcopy
from datetime import date,timedelta
import hashlib,json,math,re

HOUR_DEFINITION=dict(timezone='Asia/Seoul',start_hours=list(range(24)),end_exclusive=True,
    first_excel_hour_column=7,cell_duration_hours=1,quantity='published_detector_passages_in_one_hour')
TIMEZONE_BASIS='서울 현지 시각을 KST로 해석. 원문 범례에 UTC 오프셋은 명시되어 있지 않음.'
LIMITATIONS=[
    '기존24시간 비교와 동일한 지점·방향·구간 집합의 원문 한 시간 통과 대수를 사용합니다. 지점 대표성·검지기 정확도는 독립 검증되지 않았습니다.',
    '각 비교 날짜에 같은 공고 시각 범위를 적용합니다. 다른 날짜에도 이 공고가 시행되었다는 뜻은 아닙니다.',
    '시간 열의0시~1시 경계는 원문 범례로 확인했습니다. 서울 현지 표기를KST로 해석하며 범례에 명시적UTC오프셋은 없습니다.',
    '시간대 합계는 모든 고정 지점의 해당 시간 셀이 완비된 경우에만 표시합니다. 다른 시간의 결측은 해당 시간대와 별도로 셉니다.',
    '숫자0과 공란을 원문대로 보존합니다. 선택 시간 구간 전체가0인 지점은 의심값으로 표시하고 가용 합계에서 제외합니다. 폐쇄·무통행으로 확정하지 않습니다.',
    '공고 시간대·그 밖 시간대·24시간은 길이가 다른 관측 범위입니다. 서로의 합계 차이나 비율을 정책 감축량으로 계산하지 않습니다.',
    '공고 밖 시간도 우회·이월·동시 정책·요일·휴일·기상·외부유입의 영향을 받으므로 비처리 대조군으로 보지 않습니다.',
    '기존 도시대기 PM2.5와 기상 비교는24시간 또는 기존 집계 경계입니다. 이 교통 시간대의 노출·농도·기상보정으로 전용하지 않습니다.',
    '통과 대수는 고유 차량·구 전체 VKT·차종 연료 연식 구성·규제 준수율과 다릅니다. 배출·건강·비용·투자수익의 자동 입력으로 쓰지 않습니다.',
    '2024년1월·2025년1월 원문을 재사용합니다. 없는 날짜·지역·셀은0이나 정책 미시행을 뜻하지 않으며 새 자료 수집 또는 최신성 검증을 주장하지 않습니다.',
]
META=('date','region','district','station_id','station_name','direction','movement','latitude','longitude','address',
      'station_key','reported_day_label','calendar_weekday','valid_hours','expected_hours','published_zero_hours',
      'all_zero_suspect','partial_hour_sum','complete_day_count','source_id','source_sha256','source_file','source_sheet','source_row')


def _day(value):
    parsed=date.fromisoformat(value)
    if parsed.isoformat()!=value:raise ValueError('시간 비교 날짜 형식을 확인하세요.')
    return parsed


def _segment(row,indices):
    if not indices:return dict(observed_cells=0,complete=False,all_zero_suspect=False,count=None)
    cells=[] if row is None else [row['hourly_counts'][i] for i in indices]
    values=[v for v in cells if v is not None]
    complete=len(cells)==len(indices) and len(values)==len(indices)
    raw=sum(values) if values else None
    suspect=bool(complete and values and raw==0)
    return dict(observed_cells=len(values),complete=complete,all_zero_suspect=suspect,
                count=raw if complete and not suspect and values else None)


def _validate_row(row,sources,region):
    stamp=_day(row['date']);counts=row.get('hourly_counts')
    if (row.get('region')!=region or not isinstance(counts,list) or len(counts)!=24 or
        any(v is not None and (type(v) is not int or v<0) for v in counts) or
        row.get('calendar_weekday')!=stamp.weekday() or type(row.get('calendar_weekday')) is not int or
        type(row.get('valid_hours')) is not int or type(row.get('published_zero_hours')) is not int or row.get('expected_hours')!=24):
        raise ValueError('원문 시간 셀·지역·요일을 확인하세요.')
    values=[v for v in counts if v is not None];all_zero=len(values)==24 and sum(values)==0
    expected=dict(valid_hours=len(values),published_zero_hours=sum(v==0 for v in values),all_zero_suspect=all_zero,
        partial_hour_sum=sum(values) if values else None,
        complete_day_count=sum(values) if len(values)==24 and not all_zero else None)
    if any(row.get(k)!=v for k,v in expected.items()) or type(row.get('all_zero_suspect')) is not bool:
        raise ValueError('원문24개 시간 셀과 기존 일별 완결성·합계가 다릅니다.')
    source=sources.get(row['source_id'])
    if (source is None or source.get('observation_month')!=row['date'][:7] or
        row['source_sha256']!=source['sha256'] or row['source_file']!=source['path'] or
        type(row['source_row']) is not int or row['source_row']<2 or not isinstance(row['source_sheet'],str)):
        raise ValueError('시간 셀의 원문 파일·행 위치를 확인하세요.')
    if any(type(row[k]) not in (int,float) or not math.isfinite(row[k]) for k in ('latitude','longitude')):
        raise ValueError('시간 관측의 지점 좌표를 확인하세요.')
    identity=[row[k] for k in ('station_id','station_name','direction','movement','region','latitude','longitude')]
    if hashlib.sha256(json.dumps(identity,ensure_ascii=False).encode()).hexdigest()!=row['station_key']:
        raise ValueError('시간 관측 지점·방향·구간의 식별자가 다릅니다.')


def _period(rows,expected):
    result=dict(expected_days=expected)
    for prefix,key in (('clock','clock_total'),('outside','outside_total'),('full_day','full_day_total')):
        values=[r[key] for r in rows if r is not None and r[key] is not None]
        result[prefix+'_valid_days']=len(values)
        result[prefix+'_full_mean']=sum(values)/expected if len(values)==expected else None
    return result


def compare(material,parent,windows,announcement):
    if (not isinstance(material,dict) or material.get('version')!=1 or
        parent.get('evidence_stage')!='descriptive_fixed_detector_panel' or material.get('region')!=parent.get('region') or
        material.get('source_version',{}).get('evidence_stage')!='published_detector_hour_cells_not_policy_effect' or
        material['source_version'].get('hour_definition')!=HOUR_DEFINITION or
        material['source_version'].get('timezone_basis')!=TIMEZONE_BASIS or
        material['source_version'].get('download_performed_for_this_archive') is not False):
        raise ValueError('공고 시간대와 기존 고정 교통 지점의 범위를 확인하세요.')
    if not isinstance(announcement,dict):raise ValueError('시간대 비교에는 직접 선택한 검증 공고가 필요합니다.')
    first,last=announcement.get('start_hour'),announcement.get('end_hour');event=_day(announcement['date'])
    if (type(first) is not int or type(last) is not int or not 0<=first<last<=24 or
        not isinstance(announcement.get('id'),str) or not announcement['id'] or
        parent.get('case_comparison',{}).get('event_date')!=event.isoformat()):
        raise ValueError('공고의 같은 날짜 정시 시작·종료와 비교 시점을 확인하세요.')
    source=material['source_version'];sources={s['id']:s for s in source['verified_sources']}
    parent_sources={s['id']:s for s in parent['source_version']['verified_sources']}
    if (len(sources)!=len(source['verified_sources']) or set(sources)!=set(parent_sources) or
        any(any(sources[k][f]!=v[f] for f in ('path','sha256','bytes','url')) for k,v in parent_sources.items())):
        raise ValueError('시간 원문과 기존 전일 원문의 출처가 다릅니다.')
    dependencies={s['id']:s for s in source['verified_dependencies']}
    if len(dependencies)!=len(source['verified_dependencies']) or set(dependencies)!={'base_manifest','base_validation','base_daily_panel','geography'}:
        raise ValueError('시간 비교의 원장·경계 의존 출처가 다릅니다.')
    for dependency,key in [('base_manifest','manifest_sha256'),('base_validation','validation_sha256'),('base_daily_panel','panel_sha256')]:
        if dependencies.get(dependency,{}).get('sha256')!=parent['source_version'].get(key):
            raise ValueError('기존 전일 원장의 출처 지문이 다릅니다.')
    parent_windows={w['window']:w for w in parent['windows']}
    if len(parent_windows)!=len(windows) or len({w['id'] for w in windows})!=len(windows):raise ValueError('비교 창이 다릅니다.')
    for w in windows:
        expected=parent_windows.get(w['id'],{})
        if (any(expected.get(k)!=w[k] for k in ('start','end','expected_days')) or
            type(w['expected_days']) is not int or w['expected_days']<1 or
            (_day(w['end'])-_day(w['start'])).days+1!=w['expected_days']):raise ValueError('시간 비교의 기간이 다릅니다.')
    requested=next((w for w in windows if w['id']=='requested'),None)
    if requested is None or not _day(requested['start'])<=event<=_day(requested['end']):raise ValueError('공고일이 조회 창에 없습니다.')
    station_keys=[s['station_key'] for s in parent['stations']]
    if len(set(station_keys))!=len(station_keys) or parent['matched_sites']!=len(station_keys):raise ValueError('고정 지점 집합을 확인하세요.')
    cohort=set(station_keys);records={}
    for row in material['rows']:
        _validate_row(row,sources,parent['region']);key=(row['date'],row['station_key'])
        if key in records:raise ValueError('원문 시간 셀의 지점·날짜가 중복되었습니다.')
        records[key]=deepcopy(row)
    in_windows=lambda day:any(w['start']<=day<=w['end'] for w in windows)
    selected={k:r for k,r in records.items() if k[1] in cohort and in_windows(k[0])}
    parent_rows={(r['date'],r['station_key']):r for r in parent['source_rows'] if r['station_key'] in cohort and in_windows(r['date'])}
    if set(selected)!=set(parent_rows):raise ValueError('기존 전일 원장과 시간 벡터의 지점·날짜 결합이 누락되었습니다.')
    if any(any(row[k]!=parent_rows[key][k] for k in META) for key,row in selected.items()):
        raise ValueError('시간 셀의 원문 행·지점·전일 합계가 기존 원장과 다릅니다.')
    clock=list(range(first,last));outside=[i for i in range(24) if i not in clock]
    daily=[];summaries=[];parent_daily={(r['window'],r['date']):r for r in parent['daily']}
    for window in windows:
        part=[]
        for offset in range(window['expected_days']):
            stamp=(_day(window['start'])+timedelta(days=offset)).isoformat()
            matches=[selected.get((stamp,key)) for key in station_keys];old=parent_daily[(window['id'],stamp)]
            item=dict(window=window['id'],date=stamp,relative_day=offset+1,calendar_weekday=_day(stamp).weekday(),
                reported_day_labels=deepcopy(old['reported_day_labels']),expected_sites=len(cohort),
                source_rows=sum(r is not None for r in matches),full_day_total=old['fixed_panel_count'])
            for prefix,indices in (('clock',clock),('outside',outside)):
                cells=[_segment(row,indices) for row in matches]
                usable=[r['count'] for r in cells if r['count'] is not None]
                item.update({prefix+'_expected_hour_cells':len(cohort)*len(indices),
                    prefix+'_observed_hour_cells':sum(r['observed_cells'] for r in cells),
                    prefix+'_complete_sites':sum(r['complete'] for r in cells),
                    prefix+'_usable_sites':len(usable),prefix+'_zero_suspect_sites':sum(r['all_zero_suspect'] for r in cells),
                    prefix+'_total':sum(usable) if cohort and len(usable)==len(cohort) else None})
            daily.append(item);part.append(item)
        summaries.append(dict(window=window['id'],start=window['start'],end=window['end'],source_available=any(r['source_rows'] for r in part),
                              **_period(part,window['expected_days'])))
    by_day={r['date']:r for r in daily if r['window']=='requested'};periods=[]
    for name,offset,count in [('직전3일',-3,3),('공고일',0,1),('직후3일',1,3),('전주 같은 요일',-7,1)]:
        days=[event+timedelta(days=offset+i) for i in range(count)]
        chosen=[by_day.get(day.isoformat()) for day in days]
        periods.append(dict(period=name,start=days[0].isoformat(),end=days[-1].isoformat(),
            calendar_weekdays=[d.weekday() for d in days],reported_day_labels=[[] if r is None else deepcopy(r['reported_day_labels']) for r in chosen],
            **_period(chosen,count)))
    differences={}
    for prefix in ('clock','outside'):
        before,event_value,after,prior=[r[prefix+'_full_mean'] for r in periods]
        differences[prefix+'_after_minus_before']=None if before is None or after is None else after-before
        differences[prefix+'_event_minus_prior_week']=None if event_value is None or prior is None else event_value-prior
    return dict(version=1,region=parent['region'],evidence_stage='descriptive_announcement_clock_fixed_detectors',
        reference_announcement={k:announcement[k] for k in ('id','date','start_hour','end_hour')},
        clock_start_hours=clock,outside_start_hours=outside,clock_hours_per_site=len(clock),outside_hours_per_site=len(outside),outside_applicable=bool(outside),
        fixed_station_keys=deepcopy(station_keys),matched_sites=len(cohort),stations=deepcopy(parent['stations']),
        parent_panel_sha256=parent['source_version']['panel_sha256'],hour_definition=deepcopy(HOUR_DEFINITION),timezone_basis=TIMEZONE_BASIS,
        windows=summaries,daily=daily,case_comparison=dict(event_date=event.isoformat(),rows=periods,**differences,
            weekday_mix_adjusted=False,holiday_adjusted=False,causal_policy_effect=None),
        source_rows=[selected[k] for k in sorted(selected)],source_version=deepcopy(source),
        automatic_numeric_policy_input=False,policy_effect_validated=False,actual_implementation_intensity=None,
        causal_policy_effect=None,limitations=deepcopy(LIMITATIONS))


def checked_context(context,parent,windows,announcement):
    material=dict(version=1,region=context['region'],rows=context['source_rows'],source_version=context['source_version'])
    if compare(material,parent,windows,announcement)!=context:raise ValueError('공고 시간대의 원문·고정 지점·완결성·계산 범위가 다릅니다.')
    return context
